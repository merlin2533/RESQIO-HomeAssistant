"""Einrichtung: Kopplung per Code (Normalfall) oder manuell mit Zugangsdaten."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import voluptuous as vol
from aiohttp import ClientError
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv  # noqa: F401 - Selektoren laden
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    FileSelector,
    FileSelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CAPABILITIES_PATH,
    CONF_CODE,
    CONF_DEPARTMENTS,
    CONF_URL,
    DISCOVER_PATH,
    DOMAIN,
    PAIRING_EXCHANGE_PATH,
)
from .hub import probe_connection
from .parsing import (
    ConnectionSettings,
    InvalidSettings,
    effective_tls_warning,
    is_secure_transport_url,
    normalize_pairing_code,
    normalize_server_url,
    parse_pairing_response,
    parse_server_version,
)

HTTP_TIMEOUT_SECONDS = 15
MAX_RESPONSE_BYTES = 65536
CAPABILITIES_TIMEOUT_SECONDS = 5


def _checked_server_url(raw: str) -> str:
    """Normalisiert die Adresse; nur https (oder Loopback). Kopplung und Erkennung tragen Zugangsdaten.

    Auch im Heimnetz kein http: RESQIO lehnt Kopplung, Erkennung und Alarm ueber http ohnehin ab.
    """
    url = normalize_server_url(raw)
    if not is_secure_transport_url(url):
        raise InvalidSettings("insecure_url")
    return url


def _pairing_schema(default_url: str | None = None) -> vol.Schema:
    url_key = vol.Required(CONF_URL, default=default_url) if default_url else vol.Required(CONF_URL)
    return vol.Schema(
        {
            url_key: TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
            vol.Required(CONF_CODE): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
        }
    )


def _manual_schema(default_url: str | None = None) -> vol.Schema:
    url_key = vol.Required(CONF_URL, default=default_url) if default_url else vol.Required(CONF_URL)
    return vol.Schema(
        {
            url_key: TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
            vol.Required("username"): TextSelector(),
            vol.Required("password"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Optional("ca_file"): FileSelector(FileSelectorConfig(accept=".pem,.crt,.cer,.ca-bundle")),
        }
    )


async def _read_json(response: Any) -> Any:
    """Liest eine JSON-Antwort mit Groessenlimit."""
    if response.content_length is not None and response.content_length > MAX_RESPONSE_BYTES:
        raise ValueError("response too large")
    raw = bytearray()
    async for chunk in response.content.iter_chunked(8192):
        raw.extend(chunk)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("response too large")
    return json.loads(raw)


async def _post_json(hass: HomeAssistant, url: str, path: str, body: dict[str, Any]) -> Any:
    """POST {url}{path} mit JSON-Body. Fehler bleiben neutral."""
    session = async_get_clientsession(hass)
    try:
        async with (
            asyncio.timeout(HTTP_TIMEOUT_SECONDS),
            session.post(
                f"{url}{path}",
                json=body,
                headers={"Accept": "application/json"},
                allow_redirects=False,
            ) as response,
        ):
            if response.status == 429:
                raise InvalidSettings("rate_limited")
            if response.status == 403 and await _is_https_required(response):
                # RESQIO hat die Verbindung als ungesichert erkannt (z. B. Proxy reicht http weiter).
                raise InvalidSettings("insecure_url")
            if response.status != 200:
                raise InvalidSettings("pairing_failed")
            return await _read_json(response)
    except InvalidSettings:
        raise
    except ValueError as err:
        raise InvalidSettings("invalid_response") from err
    except (ClientError, TimeoutError, OSError) as err:
        raise InvalidSettings("cannot_connect") from err


async def _is_https_required(response: Any) -> bool:
    """403 von RESQIO mit `error: https_required`. Jeder Lesefehler zaehlt als nein."""
    try:
        data = await _read_json(response)
    except (ValueError, ClientError, TimeoutError, OSError):
        return False
    return isinstance(data, dict) and data.get("error") == "https_required"


async def _exchange_code(hass: HomeAssistant, url: str, code: str) -> Any:
    """POST {url}/api/ha-bridge/pairing/exchange."""
    return await _post_json(hass, url, PAIRING_EXCHANGE_PATH, {"code": code})


async def _discover(hass: HomeAssistant, url: str, username: str, password: str) -> Any:
    """POST {url}/api/ha-bridge/discover: Broker, CA und freigegebene Wehren zu den Zugangsdaten."""
    return await _post_json(hass, url, DISCOVER_PATH, {"username": username, "password": password})


async def _fetch_server_version(hass: HomeAssistant, url: str) -> str | None:
    """Optional und fail-open: jeder Fehler ergibt None, nie ein Abbruch der Einrichtung."""
    session = async_get_clientsession(hass)
    try:
        async with (
            asyncio.timeout(CAPABILITIES_TIMEOUT_SECONDS),
            session.get(
                f"{url}{CAPABILITIES_PATH}", headers={"Accept": "application/json"}, allow_redirects=False
            ) as response,
        ):
            if response.status != 200:
                return None
            data = await _read_json(response)
    except (ClientError, TimeoutError, OSError, ValueError):
        return None
    return parse_server_version(data)


class ResqioConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> ResqioOptionsFlow:
        return ResqioOptionsFlow()

    def __init__(self) -> None:
        # Der Code ist nur einmal gueltig. Das Ergebnis des Tauschs bleibt deshalb im Flow, damit
        # eine fehlgeschlagene Broker-Pruefung ohne neuen Code wiederholt werden kann.
        self._exchanged: tuple[str, str, ConnectionSettings, str | None] | None = None
        self._pending: ConnectionSettings | None = None
        self._tls_detail = ""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["pairing", "manual"])

    async def async_step_pairing(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._async_pairing_step("pairing", user_input)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._async_pairing_step("reauth_confirm", user_input)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._async_pairing_step("reconfigure", user_input)

    async def async_step_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Zugangsdaten + Server-Adresse: Broker, CA und die freigegebenen Wehren holt die Integration selbst."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url = _checked_server_url(user_input[CONF_URL])
                username = str(user_input["username"]).strip()
                password = str(user_input["password"])
                payload = await _discover(self.hass, url, username, password)
                if not isinstance(payload, dict):
                    raise InvalidSettings("invalid_response")
                ca_pem = await self._async_read_ca_file(user_input.get("ca_file"))
                payload = {**payload, "password": password}
                if ca_pem:
                    payload["ca_pem"] = ca_pem
                settings = parse_pairing_response(payload, url)
                settings = replace(settings, server_version=await _fetch_server_version(self.hass, url))
                await self._async_check_connection(settings)
                warning = effective_tls_warning(payload, settings)
            except InvalidSettings as err:
                errors["base"] = err.key
            else:
                if warning is not None:
                    self._pending = settings
                    self._tls_detail = warning
                    return await self.async_step_tls_notice()
                return await self._async_complete(settings)
        return self.async_show_form(step_id="manual", data_schema=_manual_schema(), errors=errors)

    async def _async_read_ca_file(self, file_id: str | None) -> str | None:
        """Liest ein hochgeladenes CA-Zertifikat (PEM). Ohne Datei: None (System-Zertifikate)."""
        if not file_id:
            return None

        def _read() -> str:
            with process_uploaded_file(self.hass, file_id) as path:
                return path.read_text(encoding="utf-8", errors="strict")

        try:
            text = await self.hass.async_add_executor_job(_read)
        except (OSError, ValueError) as err:
            raise InvalidSettings("invalid_certificate") from err
        if "BEGIN CERTIFICATE" not in text:
            raise InvalidSettings("invalid_certificate")
        return text

    async def async_step_tls_notice(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Hinweis auf eine unverschluesselte Verbindung; erst nach Bestaetigung wird gespeichert."""
        if self._pending is None:
            return self.async_abort(reason="unknown")
        if user_input is not None:
            return await self._async_complete(self._pending)
        return self.async_show_form(
            step_id="tls_notice",
            data_schema=vol.Schema({}),
            description_placeholders={"detail": self._tls_detail},
        )

    async def _async_pairing_step(self, step_id: str, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                settings, warning = await self._async_pair(user_input)
            except InvalidSettings as err:
                errors["base"] = err.key
            else:
                if warning is not None:
                    self._pending = settings
                    self._tls_detail = warning
                    return await self.async_step_tls_notice()
                return await self._async_complete(settings)
        return self.async_show_form(
            step_id=step_id,
            data_schema=_pairing_schema(self._known_server_url()),
            errors=errors,
        )

    def _known_server_url(self) -> str | None:
        """Bei Neukopplung und Umkonfiguration ist die bisherige Adresse vorbelegt."""
        if self.source == SOURCE_REAUTH:
            entry = self._get_reauth_entry()
        elif self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
        else:
            return None
        url = entry.data.get("server_url")
        return url if isinstance(url, str) and url else None

    async def _async_pair(self, user_input: dict[str, Any]) -> tuple[ConnectionSettings, str | None]:
        url = _checked_server_url(user_input[CONF_URL])
        code = normalize_pairing_code(user_input[CONF_CODE])
        cached = self._exchanged
        if cached is not None and cached[0] == url and cached[1] == code:
            _, _, settings, warning = cached
        else:
            payload = await _exchange_code(self.hass, url, code)
            settings = parse_pairing_response(payload, url)
            settings = replace(settings, server_version=await _fetch_server_version(self.hass, url))
            warning = effective_tls_warning(payload, settings)
            self._exchanged = (url, code, settings, warning)
        await self._async_check_connection(settings)
        return settings, warning

    async def _async_check_connection(self, settings: ConnectionSettings) -> None:
        """Prueft Erreichbarkeit und Login gegen den Broker, bevor etwas gespeichert wird."""
        error = await self.hass.async_add_executor_job(probe_connection, settings)
        if error is not None:
            raise InvalidSettings(error)

    async def _async_complete(self, settings: ConnectionSettings) -> ConfigFlowResult:
        """Legt den Eintrag an oder aktualisiert den bestehenden (Neukopplung, Umkonfiguration)."""
        await self.async_set_unique_id(settings.username)
        names = ", ".join(dept.name for dept in settings.departments)
        title = f"RESQIO {names}"
        data = settings.to_entry_data()
        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data=data, title=title, reason="reauth_successful"
            )
        if self.source == SOURCE_RECONFIGURE:
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(), data=data, title=title, reason="reconfigure_successful"
            )
        # Erneutes Koppeln desselben Zugangs: Zugangsdaten im bestehenden Eintrag aktualisieren.
        updates = {key: value for key, value in data.items() if value is not None or key == "ca_pem"}
        self._abort_if_unique_id_configured(updates=updates)
        return self.async_create_entry(title=title, data=data)


class ResqioOptionsFlow(OptionsFlow):
    """Optional: nur eine Auswahl der freigegebenen Wehren in diesem Home Assistant verwenden (Standard: alle)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        try:
            all_departments = ConnectionSettings.from_entry_data(entry.data).departments
        except InvalidSettings:
            return self.async_abort(reason="unknown")
        if user_input is not None:
            chosen = [
                slug for slug in user_input.get(CONF_DEPARTMENTS, []) if slug in {d.slug for d in all_departments}
            ]
            # Alle oder keine gewaehlt = kein Filter (nichts speichern), damit neue Wehren automatisch dazukommen.
            if not chosen or len(chosen) == len(all_departments):
                return self.async_create_entry(data={})
            return self.async_create_entry(data={CONF_DEPARTMENTS: chosen})
        current = [
            slug for slug in entry.options.get(CONF_DEPARTMENTS, []) if slug in {d.slug for d in all_departments}
        ]
        selected = current or [dept.slug for dept in all_departments]
        schema = vol.Schema(
            {
                vol.Optional(CONF_DEPARTMENTS, default=selected): SelectSelector(
                    SelectSelectorConfig(
                        options=[SelectOptionDict(value=d.slug, label=d.name) for d in all_departments],
                        multiple=True,
                    )
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
