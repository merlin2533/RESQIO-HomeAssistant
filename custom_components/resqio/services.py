"""Dienst resqio.create_alarm: legt aus einer Automation heraus einen Einsatz (Alarm) in RESQIO an."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol
from aiohttp import BasicAuth, ClientError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .config_flow import HTTP_TIMEOUT_SECONDS, _read_json
from .const import ALARM_PATH, DOMAIN, SERVICE_CREATE_ALARM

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
}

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
        _async_create_alarm,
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


async def _async_create_alarm(call: ServiceCall) -> ServiceResponse:
    hass = call.hass
    entry = _resolve_entry(hass, call.data.get(ATTR_ENTRY))
    settings = entry.runtime_data.settings
    if not settings.server_url:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="alarm_no_server_url")
    body = _build_body(call.data, settings.departments)

    session = async_get_clientsession(hass)
    try:
        async with (
            asyncio.timeout(HTTP_TIMEOUT_SECONDS),
            session.post(
                f"{settings.server_url}{ALARM_PATH}",
                json=body,
                headers={"Accept": "application/json"},
                auth=BasicAuth(settings.username, settings.password),
                allow_redirects=False,
            ) as response,
        ):
            status = response.status
            if status in (200, 201):
                try:
                    payload = await _read_json(response)
                except ValueError as err:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN, translation_key="alarm_invalid_response"
                    ) from err
            else:
                payload = None
                code = await _error_code(response)
    except HomeAssistantError:
        raise
    except (ClientError, TimeoutError, OSError) as err:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="alarm_cannot_connect") from err

    if payload is not None:
        if not isinstance(payload, dict) or not isinstance(payload.get("mission_id"), str):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="alarm_invalid_response")
        action = payload.get("action") if isinstance(payload.get("action"), str) else "created"
        return {"mission_id": payload["mission_id"], "action": action}

    if status == 400 and code == "department_required":
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="alarm_department_required")
    if status == 401:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="alarm_auth_failed")
    if status == 403:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key=FORBIDDEN_KEYS.get(code or "", "alarm_forbidden")
        )
    if status == 429:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="alarm_rate_limited")
    if status >= 500:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="alarm_server_error")
    raise HomeAssistantError(
        translation_domain=DOMAIN, translation_key="alarm_failed", translation_placeholders={"status": str(status)}
    )
