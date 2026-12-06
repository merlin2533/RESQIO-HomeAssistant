"""Verbindung zum RESQIO-MQTT-Broker (nur lesen) und Verteilung der Nachrichten.

Die Integration verbindet sich mit eigenen Zugangsdaten zum RESQIO-Broker, nicht
ueber die MQTT-Integration von Home Assistant. Sie abonniert je Wehr
`<root>/<slug>/#` und veroeffentlicht nie etwas.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import ssl
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import paho.mqtt.client as mqtt
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import DOMAIN, INTEGRATION_VERSION, signal_alarm_event, signal_new_topic, signal_update
from .parsing import (
    LONG_OUTAGE_SECONDS,
    TRANSPORT_WEBSOCKETS,
    ConnectionSettings,
    Kind,
    Reading,
    ReplayGuard,
    compatibility_issue,
    decode_reading,
    make_client_id,
    make_session_client_id,
)

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 10
KEEPALIVE_SECONDS = 30
# Obergrenze fuer unterschiedliche Topics je Zugang (Schutz vor unbegrenztem Wachstum).
MAX_READINGS = 1000
# Nach einem Verbinden: Topics, die der Broker in dieser Zeit nicht erneut liefert, gelten als geleert.
STALE_SWEEP_SECONDS = 30
# Bei abgelehnter Anmeldung nur noch selten erneut versuchen (z. B. kurzer ACL-Neuladen des Brokers).
AUTH_RETRY_SECONDS = 600
# Im laufenden Betrieb erst nach so vielen Ablehnungen in Folge die Neukopplung anstossen.
AUTH_REJECTIONS_BEFORE_REAUTH = 2
# MQTT-Reasoncodes fuer ungueltige Zugangsdaten bzw. nicht autorisiert (MQTT 3.1.1 / 5).
_AUTH_FAILURE_CODES = {4, 5, 134, 135}


def build_ssl_context(ca_pem: str | None) -> ssl.SSLContext:
    """Muss im Executor laufen (blockierende Zertifikatsladung).

    Eine hinterlegte CA kommt zu den System-Zertifikaten hinzu (ersetzt sie nicht): so bleibt die
    Verbindung gueltig, wenn der Broker spaeter ein oeffentliches Zertifikat bekommt.
    """
    context = ssl.create_default_context()
    if ca_pem:
        context.load_verify_locations(cadata=ca_pem)
    return context


def _new_client(settings: ConnectionSettings, client_id: str, *, persistent: bool = False) -> mqtt.Client:
    """`persistent=True`: Broker behaelt Session und verpasste QoS-1-Nachrichten (nur im Betrieb)."""
    websockets = settings.broker_transport == TRANSPORT_WEBSOCKETS
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=client_id,
        clean_session=not persistent,
        protocol=mqtt.MQTTv311,
        transport="websockets" if websockets else "tcp",
    )
    if websockets:
        client.ws_set_options(path=settings.ws_path)
    client.username_pw_set(settings.username, settings.password)
    client.reconnect_delay_set(min_delay=1, max_delay=60)
    return client


def clear_persistent_session(settings: ConnectionSettings, client_id: str) -> None:
    """Loescht die persistente Broker-Session (beim Entfernen der Integration). Blockierend, best effort."""
    done = threading.Event()

    def on_connect(_client: Any, _userdata: Any, _flags: Any, _reason: Any, _props: Any) -> None:
        done.set()

    client = _new_client(settings, client_id, persistent=False)
    client.on_connect = on_connect
    try:
        if settings.broker_tls:
            client.tls_set_context(build_ssl_context(settings.ca_pem))
        client.connect_async(settings.broker_host, settings.broker_port, KEEPALIVE_SECONDS)
        client.loop_start()
        done.wait(CONNECT_TIMEOUT_SECONDS)
    except (OSError, ValueError, ssl.SSLError):
        return
    finally:
        _shutdown(client)


def probe_connection(settings: ConnectionSettings) -> str | None:
    """Testet Erreichbarkeit und Login. Blockierend, im Executor aufrufen.

    Gibt None bei Erfolg zurueck, sonst den Fehlerschluessel `invalid_auth` oder
    `cannot_connect`. Die Meldung bleibt bewusst neutral.
    """
    outcome: dict[str, str | None] = {"error": "cannot_connect"}
    done = threading.Event()

    def on_connect(_client: Any, _userdata: Any, _flags: Any, reason: Any, _props: Any) -> None:
        if reason.is_failure:
            outcome["error"] = "invalid_auth" if reason.value in _AUTH_FAILURE_CODES else "cannot_connect"
        else:
            outcome["error"] = None
        done.set()

    client = _new_client(settings, make_client_id(settings.username, "probe"))
    client.on_connect = on_connect
    try:
        if settings.broker_tls:
            client.tls_set_context(build_ssl_context(settings.ca_pem))
        client.connect_async(settings.broker_host, settings.broker_port, KEEPALIVE_SECONDS)
        client.loop_start()
        if not done.wait(CONNECT_TIMEOUT_SECONDS):
            return "cannot_connect"
        return outcome["error"]
    except (OSError, ValueError, ssl.SSLError):
        return "cannot_connect"
    finally:
        _shutdown(client)


class ResqioHub:
    """Haelt die Verbindung und den letzten Wert je Topic (Schluessel: Slug + Topic-Rest)."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        settings: ConnectionSettings,
        on_auth_failed: Callable[[], None] | None = None,
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.settings = settings
        self.connected = False
        self.auth_failed = False
        self._on_auth_failed = on_auth_failed
        self._first_result = asyncio.Event()
        self.readings: dict[tuple[str, str], Reading] = {}
        self.last_message_at: dict[str, datetime] = {}
        self.message_count = 0
        self.reconnect_count = 0
        self.last_connected_at: datetime | None = None
        self.last_disconnected_at: datetime | None = None
        self._client: mqtt.Client | None = None
        self._replay_guard = ReplayGuard()
        self._outage_unsub: CALLBACK_TYPE | None = None
        self._sweep_unsub: CALLBACK_TYPE | None = None
        self._cap_warned = False
        self._compat_issues: dict[str, str] = {}
        self._auth_rejections = 0
        # Schluessel, die seit dem letzten Verbinden erneut eingetroffen sind.
        self._seen: set[tuple[str, str]] = set()
        # Lokale Empfangszeit je Topic (Heartbeat darf nicht von der Uhr des Servers abhaengen).
        self.received_at: dict[tuple[str, str], datetime] = {}

    # ------------------------------------------------------------------ Lebenszyklus

    async def async_start(self) -> None:
        ssl_context = None
        if self.settings.broker_tls:
            try:
                ssl_context = await self.hass.async_add_executor_job(build_ssl_context, self.settings.ca_pem)
            except (ssl.SSLError, ValueError, OSError) as err:
                raise ConfigEntryError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_ca",
                    translation_placeholders={"error": str(err)},
                ) from err
        client_id = make_session_client_id(self.settings.username, self.entry_id)
        client = _new_client(self.settings, client_id, persistent=True)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.on_subscribe = self._on_subscribe
        if ssl_context is not None:
            client.tls_set_context(ssl_context)
        client.connect_async(self.settings.broker_host, self.settings.broker_port, KEEPALIVE_SECONDS)
        client.loop_start()
        self._client = client
        self._start_outage_timer()

    async def async_wait_first_result(self, timeout: float) -> None:
        """Wartet, bis der Broker die erste Verbindung angenommen oder abgelehnt hat (Zeitablauf: kein Fehler)."""
        try:
            async with asyncio.timeout(timeout):
                await self._first_result.wait()
        except TimeoutError:
            return

    async def async_stop(self) -> None:
        client, self._client = self._client, None
        if client is None:
            return
        await self.hass.async_add_executor_job(_shutdown, client)
        self._cancel_outage_timer()
        self._cancel_sweep()
        self._clear_outage_issue()
        self._set_connected(False)

    # ------------------------------------------------------------------ Abfragen

    @property
    def base_id(self) -> str:
        """Stabiler Teil aller Entitaets-IDs dieses Zugangs (der MQTT-Benutzername)."""
        return self.settings.username

    def department_name(self, slug: str) -> str:
        return self.settings.department_name(slug)

    def reading(self, slug: str, key: str) -> Reading | None:
        return self.readings.get((slug, key))

    @property
    def client_id(self) -> str:
        return make_session_client_id(self.settings.username, self.entry_id)

    def heartbeat_at(self, slug: str, key: str) -> datetime | None:
        """Zeitpunkt des letzten Heartbeats nach lokaler Uhr (nie in der Zukunft)."""
        return self.received_at.get((slug, key))

    def snapshot(self) -> dict[str, Any]:
        """Fuer Diagnosedaten: keine Werte, nur Struktur und Zeitstempel."""
        return {
            "connected": self.connected,
            "transport": self.settings.broker_transport,
            "message_count": self.message_count,
            "reconnect_count": self.reconnect_count,
            "last_connected_at": self.last_connected_at.isoformat() if self.last_connected_at else None,
            "last_disconnected_at": self.last_disconnected_at.isoformat() if self.last_disconnected_at else None,
            "last_message_at": {slug: when.isoformat() for slug, when in self.last_message_at.items()},
            "topics": sorted(
                {f"{slug}/{key}": reading.value is not None for (slug, key), reading in self.readings.items()}.items()
            ),
        }

    # ------------------------------------------------------------------ paho-Callbacks (Thread)

    def _on_connect(self, client: mqtt.Client, _userdata: Any, flags: Any, reason: Any, _props: Any) -> None:
        if reason.is_failure:
            _LOGGER.warning("RESQIO-Broker hat die Verbindung abgelehnt (Code %s)", reason.value)
            if reason.value in _AUTH_FAILURE_CODES:
                # Falsche oder gesperrte Zugangsdaten: Neukopplung anstossen, aber nur noch selten
                # erneut versuchen (der Broker kann auch kurz seine Rechte neu geladen haben).
                client.reconnect_delay_set(min_delay=AUTH_RETRY_SECONDS, max_delay=AUTH_RETRY_SECONDS)
                self.hass.loop.call_soon_threadsafe(self._handle_auth_failure)
            return
        client.reconnect_delay_set(min_delay=1, max_delay=60)
        session_present = bool(getattr(flags, "session_present", False))
        self._replay_guard.on_connect(time.monotonic(), session_present=session_present)
        # Werte bleiben stehen (sonst wechseln alle Entitaeten kurz auf "nicht verfuegbar" und
        # Automationen loesen erneut aus); die retained Nachrichten liefern den aktuellen Stand und
        # was der Broker nicht mehr liefert, wird nach STALE_SWEEP_SECONDS verworfen.
        self.hass.loop.call_soon_threadsafe(self._begin_sync)
        for topic_filter in self.settings.topic_filters():
            client.subscribe(topic_filter, qos=1)
        self.hass.loop.call_soon_threadsafe(self._set_connected, True)
        self.hass.loop.call_soon_threadsafe(self._first_result.set)

    def _on_disconnect(self, *_args: Any) -> None:
        self._replay_guard.on_disconnect(time.monotonic())
        self.hass.loop.call_soon_threadsafe(self._set_connected, False)

    def _on_subscribe(self, _client: Any, _userdata: Any, _mid: Any, reason_codes: Any, _props: Any) -> None:
        if any(getattr(code, "is_failure", False) for code in reason_codes):
            _LOGGER.warning("RESQIO-Broker hat ein Abonnement abgelehnt; Zugang und Wehr-Freigabe pruefen")

    def _on_message(self, _client: Any, _userdata: Any, message: mqtt.MQTTMessage) -> None:
        # Die Entscheidung faellt hier, im selben Thread wie on_connect/on_disconnect und zum
        # Empfangszeitpunkt (nicht erst, wenn die Ereignisschleife die Nachricht abarbeitet).
        retained = bool(message.retain)
        live_ok = not retained and self._replay_guard.accepts_live_event(time.monotonic())
        self.hass.loop.call_soon_threadsafe(
            self._handle_message,
            message.topic,
            bytes(message.payload),
            retained,
            live_ok,
        )

    # ------------------------------------------------------------------ Loop-Thread

    @callback
    def _begin_sync(self) -> None:
        """Neues Verbinden: merken, was der Broker erneut liefert; Rest nach kurzer Frist verwerfen."""
        self._seen.clear()
        self._cancel_sweep()
        self._sweep_unsub = async_call_later(self.hass, STALE_SWEEP_SECONDS, self._sweep_stale)

    @callback
    def _cancel_sweep(self) -> None:
        if self._sweep_unsub is not None:
            self._sweep_unsub()
            self._sweep_unsub = None

    @callback
    def _sweep_stale(self, _now: datetime) -> None:
        self._sweep_unsub = None
        changed = False
        for key, reading in list(self.readings.items()):
            if key in self._seen or reading.value is None or reading.kind is Kind.ALARM_EVENT:
                continue
            self.readings[key] = dataclasses.replace(reading, value=None)
            changed = True
        if changed:
            async_dispatcher_send(self.hass, signal_update(self.entry_id), None, None)

    @callback
    def _handle_auth_failure(self) -> None:
        already = self.auth_failed
        self._auth_rejections += 1
        self._set_connected(False)
        self._first_result.set()
        # Eine einzelne Ablehnung kann ein kurzer ACL-Neuladen des Brokers sein: erst nach mehreren
        # aufeinanderfolgenden Ablehnungen (bzw. beim ersten Verbinden sofort) die Neukopplung anstossen.
        threshold = 1 if self.last_connected_at is None else AUTH_REJECTIONS_BEFORE_REAUTH
        if self._auth_rejections < threshold:
            return
        self.auth_failed = True
        if not already and self._on_auth_failed is not None:
            self._on_auth_failed()

    @callback
    def _set_connected(self, connected: bool) -> None:
        if self.connected == connected:
            return
        self.connected = connected
        if connected:
            self.auth_failed = False
            self._auth_rejections = 0
            if self.last_connected_at is not None:
                self.reconnect_count += 1
            self.last_connected_at = dt_util.utcnow()
            self._cancel_outage_timer()
            self._clear_outage_issue()
        else:
            self.last_disconnected_at = dt_util.utcnow()
            self._start_outage_timer()
        async_dispatcher_send(self.hass, signal_update(self.entry_id), None, None)

    @callback
    def _start_outage_timer(self) -> None:
        if self._outage_unsub is not None or self.auth_failed or self._client is None:
            return
        self._outage_unsub = async_call_later(self.hass, LONG_OUTAGE_SECONDS, self._raise_outage_issue)

    @callback
    def _cancel_outage_timer(self) -> None:
        if self._outage_unsub is not None:
            self._outage_unsub()
            self._outage_unsub = None

    @callback
    def _raise_outage_issue(self, _now: datetime) -> None:
        self._outage_unsub = None
        if self.connected or self.auth_failed:
            return
        self._expire_alarm_state()
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="long_outage",
            translation_placeholders={"host": self.settings.broker_host},
        )

    @callback
    def _expire_alarm_state(self) -> None:
        """Nach langem Ausfall gilt kein Alarm mehr als aktiv (sonst blieben Licht und Tore im Alarmzustand)."""
        changed = False
        for key, reading in list(self.readings.items()):
            if reading.kind in (Kind.ALARM_STATE, Kind.VEHICLE_ALERTED) and reading.value is True:
                self.readings[key] = dataclasses.replace(reading, value=False)
                changed = True
        if changed:
            async_dispatcher_send(self.hass, signal_update(self.entry_id), None, None)

    @callback
    def _check_compatibility(self, slug: str, info: dict[str, Any]) -> None:
        """Versions-Handshake auswerten: Reparaturhinweis bei zu alter Integration oder neuerem Server-Protokoll."""
        issue = compatibility_issue(info, INTEGRATION_VERSION)
        previous = self._compat_issues.get(slug)
        if issue == previous:
            return
        if previous is not None:
            ir.async_delete_issue(self.hass, DOMAIN, f"{previous}_{self.entry_id}_{slug}")
        if issue is None:
            self._compat_issues.pop(slug, None)
            return
        self._compat_issues[slug] = issue
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{issue}_{self.entry_id}_{slug}",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=issue,
            translation_placeholders={
                "installed": INTEGRATION_VERSION,
                "required": str(info.get("min_integration") or "?"),
                "server": str(info.get("server_version") or "?"),
            },
        )

    @callback
    def _clear_outage_issue(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)

    @property
    def _issue_id(self) -> str:
        return f"long_outage_{self.entry_id}"

    @callback
    def _handle_message(self, topic: str, payload: bytes, retained: bool, live_ok: bool = False) -> None:
        reading = decode_reading(self.settings.topic_root, topic, payload, retained)
        if reading is None:
            return
        self.message_count += 1
        self.last_message_at[reading.slug] = dt_util.utcnow()
        key = (reading.slug, reading.key)
        self._seen.add(key)
        if reading.kind is Kind.BRIDGE_INFO and isinstance(reading.value, dict):
            self._check_compatibility(reading.slug, reading.value)
        now = dt_util.utcnow()
        beat = reading.value if reading.kind is Kind.AVAILABILITY and isinstance(reading.value, datetime) else None
        # Retained Heartbeat (beim Verbinden): dessen Zeit gilt, hoechstens aber "jetzt"; live: Empfangszeit.
        self.received_at[key] = min(beat, now) if (beat is not None and reading.retained) else now

        if reading.kind is Kind.ALARM_EVENT and reading.value and not reading.retained and not live_ok:
            _LOGGER.info("Alarm-Ereignis %s verworfen (Nachlieferung nach Unterbrechung oder Neustart)", reading.value)
        if reading.kind is Kind.ALARM_EVENT and reading.value and not reading.retained and live_ok:
            # Ein Alarm-Ereignis loest nur aus, wenn es live ankommt. Retained Nachrichten
            # beim Verbinden waeren sonst ein falscher Alarm beim Start von Home Assistant, und
            # nachgelieferte Nachrichten einer alten persistenten Session ebenso (ReplayGuard).
            async_dispatcher_send(self.hass, signal_alarm_event(self.entry_id), reading.slug, reading.value)

        previous = self.readings.get(key)
        cap = MAX_READINGS * max(1, len(self.settings.departments))
        if previous is None and len(self.readings) >= cap:
            if not self._cap_warned:
                self._cap_warned = True
                _LOGGER.warning("RESQIO: Obergrenze von %s Topics erreicht, weitere werden ignoriert", cap)
            return
        self.readings[key] = reading
        if previous is None and reading.value is not None:
            async_dispatcher_send(self.hass, signal_new_topic(self.entry_id), key)
        async_dispatcher_send(self.hass, signal_update(self.entry_id), reading.slug, reading.key)


def _shutdown(client: mqtt.Client) -> None:
    # Erst trennen (DISCONNECT senden), dann die Schleife beenden.
    client.disconnect()
    client.loop_stop()
