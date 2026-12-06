"""RESQIO-Integration fuer Home Assistant: MQTT-Empfaenger; einzige Gegenrichtung ist der Dienst resqio.create_alarm."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.typing import ConfigType

from .const import CONF_DEPARTMENTS, DOMAIN
from .hub import ResqioHub, clear_persistent_session
from .parsing import ConnectionSettings, InvalidSettings, make_session_client_id
from .services import async_setup_services

FIRST_CONNECT_WAIT_SECONDS = 10

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.CALENDAR,
    Platform.CAMERA,
    Platform.EVENT,
    Platform.DEVICE_TRACKER,
]

type ResqioConfigEntry = ConfigEntry[ResqioHub]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Domain-weit einmal: Dienste registrieren (unabhaengig von geladenen Eintraegen)."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[ResqioHub]) -> bool:
    try:
        settings = ConnectionSettings.from_entry_data(entry.data).restricted_to(entry.options.get(CONF_DEPARTMENTS))
    except InvalidSettings as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="invalid_settings", translation_placeholders={"key": err.key}
        ) from err

    def _start_reauth() -> None:
        # Nach dem Setup: Anmeldeablehnung im laufenden Betrieb fuehrt zur Neukopplung.
        if entry.state is not ConfigEntryState.SETUP_IN_PROGRESS:
            entry.async_start_reauth(hass)

    hub = ResqioHub(hass, entry.entry_id, settings, on_auth_failed=_start_reauth)
    entry.runtime_data = hub
    # Aenderung der Wehr-Auswahl (Optionen) laedt den Eintrag neu.
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    # Erst die Plattformen registrieren, dann verbinden: retained Nachrichten
    # kommen sofort nach dem Abonnieren und muessen Entitaeten finden.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await hub.async_start()
    entry.async_on_unload(hub.async_stop)

    # Beim ersten Verbinden kurz auf die Antwort des Brokers warten: lehnt er die Anmeldung ab,
    # meldet Home Assistant das als Anmeldeproblem (Neukopplung) statt endlos zu wiederholen.
    await hub.async_wait_first_result(FIRST_CONNECT_WAIT_SECONDS)
    if hub.auth_failed:
        await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
        raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="auth_failed")
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry[ResqioHub]) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry[ResqioHub], device: DeviceEntry
) -> bool:
    """Alte Geraete (entfernte Fahrzeuge oder Wehren) duerfen geloescht werden, aktuelle nicht."""
    hub = entry.runtime_data
    for domain, identifier in device.identifiers:
        if domain != DOMAIN:
            continue
        parts = identifier.split(":")
        # <base>:<slug>[:vehicle:<id>]
        if len(parts) >= 4 and parts[-2] == "vehicle":
            slug, vehicle_id = parts[-3], parts[-1]
            current = hub.reading(slug, f"vehicles/{vehicle_id}/fms")
            if current is not None and current.value is not None:
                return False
        elif len(parts) >= 2 and any(dept.slug == parts[-1] for dept in hub.settings.departments):
            return False
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry[ResqioHub]) -> None:
    """Beim Entfernen die persistente Broker-Session loeschen (sonst sammelt der Broker Nachrichten)."""
    try:
        settings = ConnectionSettings.from_entry_data(entry.data)
    except InvalidSettings:
        return
    client_id = make_session_client_id(settings.username, entry.entry_id)
    await hass.async_add_executor_job(clear_persistent_session, settings, client_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[ResqioHub]) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
