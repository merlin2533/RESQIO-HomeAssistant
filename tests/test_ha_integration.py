"""Tests fuer Hub, Kopplungsablauf und Kalender. Brauchen Home Assistant und paho-mqtt (sonst uebersprungen)."""

from __future__ import annotations

import asyncio
import importlib
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("paho.mqtt.client")

from custom_components.resqio import config_flow
from custom_components.resqio import hub as hub_module
from custom_components.resqio.calendar import ResqioCalendar
from custom_components.resqio.parsing import (
    FmsValue,
    InvalidSettings,
    Kind,
    Reading,
    build_settings,
)


def _settings() -> Any:
    return build_settings(
        {
            "broker_host": "mqtt.example.de",
            "broker_port": 8883,
            "broker_tls": True,
            "username": "ha_test",
            "password": "geheim",
            "topic_root": "HomeAssistant",
            "departments": [{"slug": "hauptwache", "name": "Hauptwache"}],
        }
    )


def _hass() -> Any:
    hass = MagicMock()
    hass.loop.call_soon_threadsafe = lambda func, *args: func(*args)
    return hass


def _reason(value: int, *, failure: bool) -> Any:
    return SimpleNamespace(value=value, is_failure=failure)


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(hub_module, "async_dispatcher_send", lambda _hass, *args: calls.append(args))
    return calls


@pytest.mark.parametrize("code", [4, 5, 134, 135])
def test_auth_rejection_stops_reconnect_and_requests_reauth(code: int, sent: list[tuple[Any, ...]]) -> None:
    started: list[bool] = []
    hub = hub_module.ResqioHub(_hass(), "entry", _settings(), on_auth_failed=lambda: started.append(True))
    client = MagicMock()
    hub._on_connect(client, None, None, _reason(code, failure=True), None)
    client.reconnect_delay_set.assert_called_with(
        min_delay=hub_module.AUTH_RETRY_SECONDS, max_delay=hub_module.AUTH_RETRY_SECONDS
    )
    client.subscribe.assert_not_called()
    assert hub.auth_failed is True and hub.connected is False
    assert started == [True]
    # Wiederholte Ablehnung startet die Neukopplung nicht erneut.
    hub._on_connect(client, None, None, _reason(code, failure=True), None)
    assert started == [True]


def test_other_connect_failure_keeps_retrying(sent: list[tuple[Any, ...]]) -> None:
    started: list[bool] = []
    hub = hub_module.ResqioHub(_hass(), "entry", _settings(), on_auth_failed=lambda: started.append(True))
    client = MagicMock()
    hub._on_connect(client, None, None, _reason(3, failure=True), None)  # Server nicht verfuegbar
    client.disconnect.assert_not_called()
    assert hub.auth_failed is False and started == []


def test_connect_keeps_readings_and_sweeps_unseen_ones(
    sent: list[tuple[Any, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hub_module, "async_call_later", MagicMock())
    hub = hub_module.ResqioHub(_hass(), "entry", _settings())
    kept = Reading("hauptwache", "alarm/state", Kind.ALARM_STATE, "", True, True)
    gone = Reading("hauptwache", "maintenance/open/total", Kind.MAINTENANCE_TOTAL, "", 3, True)
    hub.readings[("hauptwache", "alarm/state")] = kept
    hub.readings[("hauptwache", "maintenance/open/total")] = gone
    client = MagicMock()
    hub._on_connect(client, None, None, _reason(0, failure=False), None)
    # Werte bleiben beim Verbinden stehen (keine Fehlausloesung durch "nicht verfuegbar").
    assert len(hub.readings) == 2 and hub.connected is True
    client.subscribe.assert_called()
    hub._handle_message("HomeAssistant/hauptwache/alarm/state", b"idle", True)
    hub._sweep_stale(None)  # type: ignore[arg-type]
    assert hub.readings[("hauptwache", "alarm/state")].value is False
    assert hub.readings[("hauptwache", "maintenance/open/total")].value is None


def test_first_result_wait_returns_after_timeout() -> None:
    hub = hub_module.ResqioHub(MagicMock(), "entry", _settings())
    asyncio.run(hub.async_wait_first_result(0.01))
    assert hub.auth_failed is False


# --------------------------------------------------------------------------- Kopplungsablauf


def test_pairing_exchange_is_not_repeated_after_broker_check_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    exchanges: list[tuple[str, str]] = []
    payload = {
        "broker_host": "mqtt.example.de",
        "broker_port": 8883,
        "broker_tls": False,
        "username": "ha_test",
        "password": "geheim",
        "departments": [{"slug": "hauptwache", "name": "Hauptwache"}],
        "tls_warning": True,
    }

    async def fake_exchange(_hass: Any, url: str, code: str) -> Any:
        exchanges.append((url, code))
        return payload

    async def fake_version(_hass: Any, _url: str) -> str | None:
        return "6.12.3"

    results = iter(["cannot_connect", None])

    async def executor(_func: Any, _settings: Any) -> str | None:
        return next(results)

    monkeypatch.setattr(config_flow, "_exchange_code", fake_exchange)
    monkeypatch.setattr(config_flow, "_fetch_server_version", fake_version)
    flow = config_flow.ResqioConfigFlow()
    flow.hass = SimpleNamespace(async_add_executor_job=executor)  # type: ignore[assignment]
    user_input = {"url": "https://resqio.example.de/", "code": "abcd-1234"}

    with pytest.raises(InvalidSettings) as failure:
        asyncio.run(flow._async_pair(user_input))
    assert failure.value.key == "cannot_connect"

    settings, warning = asyncio.run(flow._async_pair(user_input))
    assert exchanges == [("https://resqio.example.de", "ABCD1234")]  # nur ein Tausch
    assert settings.server_version == "6.12.3"
    assert warning == ""  # tls_warning wird angezeigt (Text leer, Server meldete nur true)


# --------------------------------------------------------------------------- Kalender


def _calendar(hub: Any, ident: str = "lf-10") -> ResqioCalendar:
    return ResqioCalendar(
        hub, "hauptwache", f"reservations/vehicle/{ident}", Kind.RESERVATIONS_VEHICLE, vehicle_id=ident
    )


def _hub_with(*readings: Reading) -> Any:
    hub = hub_module.ResqioHub(MagicMock(), "entry", _settings())
    for reading in readings:
        hub.readings[(reading.slug, reading.key)] = reading
    return hub


def _reservation(ident: str, value: Any) -> Reading:
    return Reading("hauptwache", f"reservations/vehicle/{ident}", Kind.RESERVATIONS_VEHICLE, ident, value, True)


def test_vehicle_calendar_name_is_plain_and_device_carries_the_vehicle() -> None:
    fms = Reading("hauptwache", "vehicles/lf-10/fms", Kind.VEHICLE_FMS, "lf-10", FmsValue(2, "x", "LF 10/6"), True)
    calendar = _calendar(_hub_with(_reservation("lf-10", {"name": None, "items": []}), fms))
    assert calendar.device_info["name"] == "LF 10/6"


def test_calendar_reads_items_from_object_payload() -> None:
    start = datetime(2999, 1, 1, 8, tzinfo=UTC)
    end = datetime(2999, 1, 1, 12, tzinfo=UTC)
    value = {"name": None, "items": [{"id": "r1", "start": start, "end": end}]}
    calendar = _calendar(_hub_with(_reservation("lf-10", value)))
    assert [(e.start, e.end) for e in calendar._events()] == [(start, end)]


def _flags(session_present: bool) -> Any:
    return SimpleNamespace(session_present=session_present)


def test_stale_session_replay_does_not_trigger_alarm_event(sent: list[tuple[Any, ...]]) -> None:
    hub = hub_module.ResqioHub(_hass(), "entry", _settings())
    client = MagicMock()
    hub._on_connect(client, None, _flags(True), _reason(0, failure=False), None)
    sent.clear()
    hub._handle_message("HomeAssistant/hauptwache/alarm/event", b"neu", False)
    assert not any(args and args[0] == hub_module.signal_alarm_event("entry") for args in sent)


def test_live_alarm_event_on_fresh_session_triggers(sent: list[tuple[Any, ...]]) -> None:
    hub = hub_module.ResqioHub(_hass(), "entry", _settings())
    hub._on_connect(MagicMock(), None, _flags(False), _reason(0, failure=False), None)
    sent.clear()
    hub._handle_message("HomeAssistant/hauptwache/alarm/event", b"neu", False, True)
    assert any(args and args[0] == hub_module.signal_alarm_event("entry") for args in sent)


def test_replayed_alarm_event_is_dropped(sent: list[tuple[Any, ...]]) -> None:
    hub = hub_module.ResqioHub(_hass(), "entry", _settings())
    hub._handle_message("HomeAssistant/hauptwache/alarm/event", b"neu", False, False)
    assert not any(args and args[0] == hub_module.signal_alarm_event("entry") for args in sent)


def test_operation_client_is_persistent_and_probe_is_not() -> None:
    settings = _settings()
    persistent = hub_module._new_client(settings, "resqio-ha-x", persistent=True)
    probe = hub_module._new_client(settings, "resqio-ha-x-probe")
    assert persistent._clean_session is False
    assert probe._clean_session is True


def test_websocket_transport_sets_path() -> None:
    settings = build_settings(
        {
            "broker_host": "resqio.example.de",
            "broker_port": 443,
            "broker_tls": True,
            "broker_transport": "websockets",
            "ws_path": "/mqtt-ws",
            "username": "ha_test",
            "password": "geheim",
            "departments": [{"slug": "hauptwache", "name": "Hauptwache"}],
        }
    )
    client = hub_module._new_client(settings, "resqio-ha-x")
    assert client._transport == "websockets"
    assert client._websocket_path == "/mqtt-ws"


@pytest.mark.parametrize("platform", ["binary_sensor", "sensor", "calendar", "camera", "event", "device_tracker"])
def test_platform_modules_import_and_define_setup(platform: str) -> None:
    module = importlib.import_module(f"custom_components.resqio.{platform}")
    assert callable(module.async_setup_entry)


def _options_flow(entry_options: dict[str, Any]) -> Any:
    entry = SimpleNamespace(
        data={
            **_settings().to_entry_data(),
            "departments": [{"slug": "a", "name": "A"}, {"slug": "b", "name": "B"}, {"slug": "c", "name": "C"}],
        },
        options=entry_options,
    )
    flow = config_flow.ResqioOptionsFlow()
    flow.hass = MagicMock()
    flow.hass.config_entries.async_get_known_entry.return_value = entry
    flow.handler = "entry-id"
    return flow


def test_options_flow_saves_subset_and_treats_all_or_none_as_no_filter() -> None:
    flow = _options_flow({})
    result = asyncio.run(flow.async_step_init({"departments": ["a", "c"]}))
    assert result["data"] == {"departments": ["a", "c"]}
    assert asyncio.run(_options_flow({}).async_step_init({"departments": ["a", "b", "c"]}))["data"] == {}
    assert asyncio.run(_options_flow({}).async_step_init({"departments": []}))["data"] == {}
    assert asyncio.run(_options_flow({}).async_step_init({"departments": ["x"]}))["data"] == {}
    form = asyncio.run(_options_flow({"departments": ["b"]}).async_step_init())
    assert form["type"].value == "form" and form["step_id"] == "init"
