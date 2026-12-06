"""Tests fuer Hub, Kopplungsablauf und Kalender. Brauchen Home Assistant und paho-mqtt (sonst uebersprungen)."""

from __future__ import annotations

import asyncio
import importlib
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import aiohttp
import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("paho.mqtt.client")

from custom_components.resqio import config_flow, services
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


# --------------------------------------------------------------------------- Dienst create_alarm


class _FakeResponse:
    def __init__(self, status: int, payload: Any) -> None:
        self.status = status
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.content_length = len(raw)
        self.content = self
        self._raw = raw

    async def iter_chunked(self, size: int) -> Any:
        for i in range(0, len(self._raw), size):
            yield self._raw[i : i + size]

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        return None


def _alarm_call(
    monkeypatch: pytest.MonkeyPatch,
    response: Any,
    data: dict[str, Any] | None = None,
    *,
    departments: list[dict[str, str]] | None = None,
    options: dict[str, Any] | None = None,
    entry_out: list[Any] | None = None,
    server_url: str = "https://resqio.example.de",
) -> tuple[Any, list[dict[str, Any]]]:
    """Ruft den Dienst gegen einen gemockten Server auf; liefert (Ergebnis, gesendete Anfragen)."""
    requests: list[dict[str, Any]] = []

    def post(url: str, **kwargs: Any) -> Any:
        requests.append({"url": url, **kwargs})
        if isinstance(response, BaseException):
            raise response
        return response

    monkeypatch.setattr(services, "async_get_clientsession", lambda _hass: SimpleNamespace(post=post))
    entry_data = {
        **_settings().to_entry_data(),
        "server_url": server_url,
        "departments": departments or [{"slug": "hauptwache", "name": "Hauptwache"}],
    }
    settings = build_settings(entry_data, server_url=server_url).restricted_to((options or {}).get("departments"))
    entry = SimpleNamespace(
        entry_id="e1",
        state=services.ConfigEntryState.LOADED,
        runtime_data=SimpleNamespace(settings=settings),
        async_start_reauth=MagicMock(),
    )
    if entry_out is not None:
        entry_out.append(entry)
    hass = MagicMock()
    hass.config_entries.async_entries.return_value = [entry]
    call = SimpleNamespace(data=services.SERVICE_SCHEMA(data or {}), context=SimpleNamespace(id="ctx-1"))
    return asyncio.run(services._async_create_alarm(hass, call)), requests


def _alarm_error(
    monkeypatch: pytest.MonkeyPatch, response: Any, data: dict[str, Any] | None = None, **kwargs: Any
) -> Any:
    with pytest.raises(services.HomeAssistantError) as err:
        _alarm_call(monkeypatch, response, data, **kwargs)
    return err.value


def test_create_alarm_success_sends_basic_auth_and_single_department(monkeypatch: pytest.MonkeyPatch) -> None:
    result, requests = _alarm_call(
        monkeypatch,
        _FakeResponse(201, {"success": True, "mission_id": "m-1", "action": "created"}),
        {"keyword": " B3 ", "text": "", "request_id": "abc"},
    )
    assert result == {"mission_id": "m-1", "action": "created"}
    (request,) = requests
    assert request["url"] == "https://resqio.example.de/api/ha-bridge/alarm"
    assert request["json"] == {"keyword": "B3", "request_id": "abc", "department": "hauptwache"}
    assert request["auth"].login == "ha_test" and request["auth"].password == "geheim"
    assert request["allow_redirects"] is False


def test_create_alarm_duplicate_returns_already_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    result, _ = _alarm_call(
        monkeypatch, _FakeResponse(200, {"success": True, "mission_id": "m-1", "action": "already_exists"})
    )
    assert result == {"mission_id": "m-1", "action": "already_exists"}


def test_create_alarm_multiple_departments_not_guessed(monkeypatch: pytest.MonkeyPatch) -> None:
    departments = [{"slug": "a", "name": "A"}, {"slug": "b", "name": "B"}]
    _, requests = _alarm_call(
        monkeypatch,
        _FakeResponse(201, {"mission_id": "m", "action": "created"}),
        {"department": "b"},
        departments=departments,
    )
    assert requests[0]["json"] == {"department": "b", "request_id": "ctx-1"}
    _, requests = _alarm_call(
        monkeypatch, _FakeResponse(201, {"mission_id": "m", "action": "created"}), departments=departments
    )
    assert requests[0]["json"] == {"request_id": "ctx-1"}


@pytest.mark.parametrize(
    ("status", "payload", "key"),
    [
        (400, {"error": "department_required"}, "alarm_department_required"),
        (403, {"error": "department_disabled"}, "alarm_department_disabled"),
        (403, {"error": "access_not_allowed"}, "alarm_access_not_allowed"),
        (403, {"error": "department_not_allowed"}, "alarm_department_not_allowed"),
        (403, {"error": "disabled"}, "alarm_disabled"),
        (403, {"error": "https_required"}, "alarm_https_required"),
        (429, {"error": "throttled"}, "alarm_throttled"),
        (429, {"error": "rate_limited"}, "alarm_rate_limited"),
        (403, b"<html>", "alarm_forbidden"),
        (401, {"error": "unauthorized"}, "alarm_auth_failed"),
        (429, {}, "alarm_rate_limited"),
        (502, b"bad gateway", "alarm_server_error"),
        (404, {}, "alarm_failed"),
        (201, {"success": True, "mission_id": "m"}, "alarm_invalid_response"),
        (200, {"mission_id": 5, "action": "created"}, "alarm_invalid_response"),
        (200, b"nope", "alarm_invalid_response"),
    ],
)
def test_create_alarm_maps_server_errors(monkeypatch: pytest.MonkeyPatch, status: int, payload: Any, key: str) -> None:
    error = _alarm_error(monkeypatch, _FakeResponse(status, payload))
    assert error.translation_key == key and error.translation_domain == "resqio"


def test_create_alarm_validation_errors_are_service_validation_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(
        _alarm_error(monkeypatch, _FakeResponse(403, {"error": "department_disabled"})), services.ServiceValidationError
    )
    assert not isinstance(_alarm_error(monkeypatch, _FakeResponse(401, {})), services.ServiceValidationError)


def test_create_alarm_connection_not_established(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = services.ClientConnectorError(MagicMock(), OSError("refused"))
    assert _alarm_error(monkeypatch, refused).translation_key == "alarm_cannot_connect"


@pytest.mark.parametrize("failure", [TimeoutError(), services.ClientError("abgebrochen"), OSError("reset")])
def test_create_alarm_failure_after_sending_is_result_unknown(
    monkeypatch: pytest.MonkeyPatch, failure: BaseException
) -> None:
    assert _alarm_error(monkeypatch, failure).translation_key == "alarm_result_unknown"


def test_create_alarm_body_read_failure_is_result_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Broken(_FakeResponse):
        async def iter_chunked(self, size: int) -> Any:
            raise aiohttp.ClientPayloadError("abgebrochen")
            yield b""

    error = _alarm_error(monkeypatch, _Broken(201, {"mission_id": "m", "action": "created"}))
    assert error.translation_key == "alarm_result_unknown"


def test_create_alarm_mission_id_may_be_null(monkeypatch: pytest.MonkeyPatch) -> None:
    result, _ = _alarm_call(
        monkeypatch, _FakeResponse(200, {"success": True, "mission_id": None, "action": "already_exists"})
    )
    assert result == {"mission_id": None, "action": "already_exists"}


def test_create_alarm_auto_request_id_from_context_and_explicit_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    ok = {"mission_id": "m", "action": "created"}
    _, requests = _alarm_call(monkeypatch, _FakeResponse(201, ok))
    assert requests[0]["json"]["request_id"] == "ctx-1"
    _, requests = _alarm_call(monkeypatch, _FakeResponse(201, ok), {"request_id": "eigene"})
    assert requests[0]["json"]["request_id"] == "eigene"


def test_create_alarm_restricted_option_uses_remaining_department_as_default(monkeypatch: pytest.MonkeyPatch) -> None:
    departments = [{"slug": "a", "name": "A"}, {"slug": "b", "name": "B"}]
    _, requests = _alarm_call(
        monkeypatch,
        _FakeResponse(201, {"mission_id": "m", "action": "created"}),
        departments=departments,
        options={"departments": ["b"]},
    )
    assert requests[0]["json"]["department"] == "b"


def test_create_alarm_rejects_department_deselected_in_options_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    departments = [{"slug": "a", "name": "A"}, {"slug": "b", "name": "B"}]
    requests: list[Any] = []
    with pytest.raises(services.ServiceValidationError) as err:
        _, requests = _alarm_call(
            monkeypatch,
            _FakeResponse(201, {"mission_id": "m", "action": "created"}),
            {"department": "a"},
            departments=departments,
            options={"departments": ["b"]},
        )
    assert err.value.translation_key == "alarm_department_not_allowed"
    assert requests == []


def test_create_alarm_401_starts_reauth(monkeypatch: pytest.MonkeyPatch) -> None:
    entries: list[Any] = []
    assert _alarm_error(monkeypatch, _FakeResponse(401, {}), entry_out=entries).translation_key == "alarm_auth_failed"
    entries[0].async_start_reauth.assert_called_once()


def test_create_alarm_non_latin1_password_is_auth_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(services, "BasicAuth", MagicMock(side_effect=UnicodeEncodeError("latin-1", "ß€", 1, 2, "x")))
    entries: list[Any] = []
    error = _alarm_error(monkeypatch, _FakeResponse(201, {}), entry_out=entries)
    assert error.translation_key == "alarm_auth_failed"
    entries[0].async_start_reauth.assert_called_once()


def test_create_alarm_service_registered_with_optional_response() -> None:
    hass = MagicMock()
    services.async_setup_services(hass)
    args, kwargs = hass.services.async_register.call_args
    assert args[:2] == ("resqio", "create_alarm")
    assert kwargs["supports_response"] is services.SupportsResponse.OPTIONAL


def test_create_alarm_schema_limits_lengths() -> None:
    with pytest.raises(services.vol.Invalid):
        services.SERVICE_SCHEMA({"keyword": "x" * 101})
    assert services.SERVICE_SCHEMA({"location": "x" * 255})["location"] == "x" * 255


def _entries_hass(*entries: Any) -> Any:
    hass = MagicMock()
    hass.config_entries.async_entries.return_value = list(entries)
    return hass


def test_create_alarm_entry_resolution() -> None:
    def loaded(entry_id: str) -> Any:
        return SimpleNamespace(entry_id=entry_id, state=services.ConfigEntryState.LOADED, runtime_data=object())

    with pytest.raises(services.ServiceValidationError) as none_err:
        services._resolve_entry(_entries_hass(), None)
    assert none_err.value.translation_key == "alarm_no_entry"
    with pytest.raises(services.ServiceValidationError) as many_err:
        services._resolve_entry(_entries_hass(loaded("a"), loaded("b")), None)
    assert many_err.value.translation_key == "alarm_multiple_entries"
    assert services._resolve_entry(_entries_hass(loaded("a"), loaded("b")), "b").entry_id == "b"
    with pytest.raises(services.ServiceValidationError) as unknown_err:
        services._resolve_entry(_entries_hass(loaded("a")), "zzz")
    assert unknown_err.value.translation_key == "alarm_entry_not_found"
    assert services._resolve_entry(_entries_hass(loaded("a")), "").entry_id == "a"


@pytest.mark.parametrize("url", ["http://resqio.example.de", "http://192.168.1.5:3000", "http://resqio.local"])
def test_create_alarm_refuses_unencrypted_url_without_sending(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    # Ein Sendeversuch wuerde AssertionError werfen statt der Validierungsmeldung: es geht nichts raus.
    with pytest.raises(services.ServiceValidationError) as err:
        _alarm_call(monkeypatch, AssertionError("darf nicht senden"), server_url=url)
    assert err.value.translation_key == "alarm_https_required"


def test_create_alarm_allows_loopback_http(monkeypatch: pytest.MonkeyPatch) -> None:
    result, requests = _alarm_call(
        monkeypatch, _FakeResponse(201, {"mission_id": "m", "action": "created"}), server_url="http://127.0.0.1:3000"
    )
    assert result == {"mission_id": "m", "action": "created"}
    assert requests[0]["url"] == "http://127.0.0.1:3000/api/ha-bridge/alarm"


# --------------------------------------------------------------------------- Kopplung nur ueber HTTPS


@pytest.mark.parametrize("url", ["http://resqio.example.de", "http://192.168.1.5:3000", "http://resqio.local"])
def test_pairing_refuses_http_even_in_lan(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    async def fake_exchange(*_args: Any) -> Any:
        raise AssertionError("darf ueber http nicht senden")

    monkeypatch.setattr(config_flow, "_exchange_code", fake_exchange)
    flow = config_flow.ResqioConfigFlow()
    with pytest.raises(InvalidSettings) as failure:
        asyncio.run(flow._async_pair({"url": url, "code": "abcd-1234"}))
    assert failure.value.key == "insecure_url"


@pytest.mark.parametrize("url", ["https://resqio.local", "http://localhost:3000", "http://127.0.0.1:3000"])
def test_checked_server_url_accepts_https_and_loopback(url: str) -> None:
    assert config_flow._checked_server_url(url) == url


@pytest.mark.parametrize(
    ("response", "key"),
    [
        (_FakeResponse(403, {"success": False, "error": "https_required"}), "insecure_url"),
        (_FakeResponse(403, {"error": "other"}), "pairing_failed"),
        (_FakeResponse(403, b"<html>forbidden</html>"), "pairing_failed"),
    ],
)
def test_post_json_maps_server_https_required(monkeypatch: pytest.MonkeyPatch, response: Any, key: str) -> None:
    monkeypatch.setattr(
        config_flow, "async_get_clientsession", lambda _hass: SimpleNamespace(post=lambda *_a, **_k: response)
    )
    with pytest.raises(InvalidSettings) as failure:
        asyncio.run(config_flow._exchange_code(None, "https://resqio.example.de", "ABCD1234"))
    assert failure.value.key == key


def test_manual_setup_refuses_http(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_discover(*_args: Any) -> Any:
        raise AssertionError("darf ueber http nicht senden")

    monkeypatch.setattr(config_flow, "_discover", fake_discover)
    flow = config_flow.ResqioConfigFlow()
    flow.hass = SimpleNamespace()  # type: ignore[assignment]
    shown: dict[str, Any] = {}
    flow.async_show_form = lambda **kwargs: shown.update(kwargs) or kwargs  # type: ignore[method-assign]
    asyncio.run(flow.async_step_manual({"url": "http://192.168.1.5:3000", "username": "ha_x", "password": "pw"}))
    assert shown["errors"] == {"base": "insecure_url"}
