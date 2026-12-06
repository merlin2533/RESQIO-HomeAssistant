"""Dienst resqio.create_alarm: legt aus einer Automation heraus einen Einsatz (Alarm) in RESQIO an."""

from __future__ import annotations

import asyncio
from functools import partial
from typing import Any

import voluptuous as vol
from aiohttp import BasicAuth, ClientConnectorError, ClientError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .config_flow import HTTP_TIMEOUT_SECONDS, _read_json
from .const import ALARM_PATH, DOMAIN, SERVICE_CREATE_ALARM
from .parsing import is_secure_transport_url

ATTR_ENTRY = "config_entry_id"
ATTR_DEPARTMENT = "department"
ATTR_KEYWORD = "keyword"
ATTR_TEXT = "text"
ATTR_LOCATION = "location"
ATTR_REQUEST_ID = "request_id"

# Grenzen wie auf dem Server (Stichwort, Text, Ort, Idempotenzschluessel)
BODY_FIELDS: dict[str, int] = {
    ATTR_DEPARTMENT: 100,
    ATTR_KEYWORD: 100,
    ATTR_TEXT: 1000,
    ATTR_LOCATION: 255,
    ATTR_REQUEST_ID: 100,
}

# Fehlercodes des Servers (Feld "error" bei 403) -> Uebersetzungsschluessel
FORBIDDEN_KEYS = {
    "access_not_allowed": "alarm_access_not_allowed",
    "department_not_allowed": "alarm_department_not_allowed",
    "department_disabled": "alarm_department_disabled",
    "disabled": "alarm_disabled",
    "https_required": "alarm_https_required",
}

OK_STATUSES = (200, 201)

SERVICE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ENTRY): cv.string,
        **{vol.Optional(name): vol.All(cv.string, vol.Length(max=limit)) for name, limit in BODY_FIELDS.items()},
    }
)


def async_setup_services(hass: HomeAssistant) -> None:
    """Registriert den Dienst einmal je Home Assistant."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_CREATE_ALARM,
        partial(_async_create_alarm, hass),
        schema=SERVICE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )


def _resolve_entry(hass: HomeAssistant, entry_id: str | None) -> Any:
    """Der angegebene oder - bei genau einem geladenen Eintrag - der einzige Eintrag."""
    loaded = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED and getattr(entry, "runtime_data", None) is not None
    ]
    if entry_id:
        for entry in loaded:
            if entry.entry_id == entry_id:
                return entry
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="alarm_entry_not_found")
    if not loaded:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="alarm_no_entry")
    if len(loaded) > 1:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="alarm_multiple_entries")
    return loaded[0]


def _build_body(data: dict[str, Any], departments: tuple[Any, ...]) -> dict[str, str]:
    body: dict[str, str] = {}
    for name in BODY_FIELDS:
        value = str(data.get(name, "")).strip()
        if value:
            body[name] = value
    # Genau eine freigegebene Wehr: deren Kuerzel mitschicken, damit der Aufruf eindeutig ist.
    if ATTR_DEPARTMENT not in body and len(departments) == 1:
        body[ATTR_DEPARTMENT] = departments[0].slug
    return body


async def _error_code(response: Any) -> str | None:
    """Fehlercode aus dem JSON-Rumpf einer Fehlerantwort (neutral bei allem Unlesbaren)."""
    try:
        payload = await _read_json(response)
    except (ValueError, ClientError):
        return None
    if isinstance(payload, dict) and isinstance(payload.get("error"), str):
        return payload["error"]
    return None


def _fail(key: str, *, validation: bool = False, **placeholders: str) -> HomeAssistantError:
    cls = ServiceValidationError if validation else HomeAssistantError
    return cls(translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders or None)


def _auth_failed(hass: HomeAssistant, entry: Any) -> HomeAssistantError:
    """Zugangsdaten abgelehnt (oder nicht uebertragbar): Neukopplung anstossen."""
    entry.async_start_reauth(hass)
    return _fail("alarm_auth_failed")


def _result(payload: Any) -> dict[str, Any]:
    """Erfolgsantwort pruefen. mission_id darf null sein (Erstausloesung laeuft noch), action nicht."""
    if not isinstance(payload, dict) or not isinstance(payload.get("action"), str):
        raise _fail("alarm_invalid_response")
    mission_id = payload.get("mission_id")
    if mission_id is not None and not isinstance(mission_id, str):
        raise _fail("alarm_invalid_response")
    return {"mission_id": mission_id, "action": payload["action"]}


async def _async_create_alarm(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    entry = _resolve_entry(hass, call.data.get(ATTR_ENTRY))
    settings = entry.runtime_data.settings
    if not settings.server_url:
        raise _fail("alarm_no_server_url", validation=True)
    # Nur gesicherte Verbindung: die Zugangsdaten gelten auch fuer den Broker und gehen nie im Klartext
    # uebers Netz, auch nicht im Heimnetz. Zertifikatspruefung bleibt an (Standard-Session von HA).
    if not is_secure_transport_url(settings.server_url):
        raise _fail("alarm_https_required", validation=True)
    body = _build_body(call.data, settings.departments)
    # Explizit gewaehlte Wehr, die in den Optionen des Eintrags abgewaehlt ist: nicht senden.
    if ATTR_DEPARTMENT in body and body[ATTR_DEPARTMENT] not in {dept.slug for dept in settings.departments}:
        raise _fail("alarm_department_not_allowed", validation=True)
    # Ohne eigene request_id die Kontext-ID des Aufrufs: Wiederholungen desselben Aufrufs doppeln nicht.
    body.setdefault(ATTR_REQUEST_ID, call.context.id)

    try:
        auth = BasicAuth(settings.username, settings.password)
    except UnicodeEncodeError as err:  # Passwort nicht latin-1: so nicht uebertragbar
        raise _auth_failed(hass, entry) from err

    session = async_get_clientsession(hass)
    status: int | None = None
    payload: Any = None
    code: str | None = None
    try:
        async with (
            asyncio.timeout(HTTP_TIMEOUT_SECONDS),
            session.post(
                f"{settings.server_url}{ALARM_PATH}",
                json=body,
                headers={"Accept": "application/json"},
                auth=auth,
                allow_redirects=False,
            ) as response,
        ):
            status = response.status
            if status in OK_STATUSES:
                try:
                    payload = await _read_json(response)
                except ValueError as err:
                    raise _fail("alarm_invalid_response") from err
            else:
                code = await _error_code(response)
    except HomeAssistantError:
        raise
    except ClientConnectorError as err:
        raise _fail("alarm_cannot_connect") from err
    except (ClientError, TimeoutError, OSError) as err:
        # Eine Ablehnung steht mit dem Status schon fest; sonst ist offen, ob der Einsatz angelegt wurde.
        if status is None or status in OK_STATUSES:
            raise _fail("alarm_result_unknown") from err

    if status in OK_STATUSES:
        return _result(payload)
    if status == 400 and code == "department_required":
        raise _fail("alarm_department_required", validation=True)
    if status == 401:
        raise _auth_failed(hass, entry)
    if status == 403:
        raise _fail(FORBIDDEN_KEYS.get(code or "", "alarm_forbidden"), validation=True)
    if status == 429 and code == "throttled":
        raise _fail("alarm_throttled")
    if status == 429:
        raise _fail("alarm_rate_limited")
    if status is not None and status >= 500:
        raise _fail("alarm_server_error")
    raise _fail("alarm_failed", status=str(status))
