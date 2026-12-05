"""Sensoren: Alarmdaten, Fahrzeuge, Personal (Zahlen), Wartung, Veranstaltungen, Sperrungen."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import ResqioDiagnosticEntity, ResqioEntity, ResqioStateMixin, async_setup_dynamic, jsonable, vehicle_label
from .hub import ResqioHub
from .parsing import MAX_STATE_LENGTH, PERSONNEL_METRICS, FmsValue, Kind, humanize_slug


def _field(name: str) -> Callable[[Any], Any]:
    return lambda value: value.get(name) if isinstance(value, dict) else None


def _identity(value: Any) -> Any:
    return value


def _as_count(value: Any) -> int | None:
    return len(value) if isinstance(value, list) else None


def _alarm_status(value: Any) -> str | None:
    if value is None:
        return None
    return "alarm" if value else "idle"


def _fms_label(value: Any) -> str | None:
    return value.label if isinstance(value, FmsValue) else None


def _category_count(value: Any) -> int | None:
    return value.get("count") if isinstance(value, dict) else None


def _title(value: Any) -> str | None:
    return value.get("title") if isinstance(value, dict) else None


def _gauge_value(value: Any) -> float | None:
    return value.get("value") if isinstance(value, dict) else None


def _news_title(value: Any) -> str | None:
    return value[0].get("title") if isinstance(value, list) and value else None


def _named_count(value: Any) -> int | None:
    return value.get("count") if isinstance(value, dict) else None


class ResqioSensor(ResqioStateMixin, ResqioEntity, SensorEntity):
    """Ein Sensor, dessen Wert aus dem zuletzt empfangenen Topic-Wert gezogen wird."""

    # Lange Texte und Listen (Alarmtext, Meldungen, Termine) nicht in der Recorder-Datenbank ablegen.
    _unrecorded_attributes = frozenset({"volltext", "meldungen", "veranstaltungen", "sperrungen", "fahrzeuge"})

    def __init__(
        self,
        hub: ResqioHub,
        slug: str,
        key: str,
        extract: Callable[[Any], Any],
        *,
        field: str = "",
        translation_key: str | None = None,
        name: str | None = None,
        device_class: SensorDeviceClass | None = None,
        state_class: SensorStateClass | None = None,
        attributes: Callable[[Any], dict[str, Any]] | None = None,
        icon: str | None = None,
        enabled_default: bool = True,
        vehicle: tuple[str, str] | None = None,
        name_fn: Callable[[Any], str | None] | None = None,
    ) -> None:
        super().__init__(hub, slug, key, field=field, translation_key=translation_key, name=name, vehicle=vehicle)
        self._name_fn = name_fn
        self._attr_entity_registry_enabled_default = enabled_default
        self._extract = extract
        self._attributes_fn = attributes
        self._attr_device_class = device_class
        self._attr_state_class = state_class
        self._attr_icon = icon

    @property
    def name(self) -> str | None:
        """Name aus dem aktuellen Wert (Kategorie, Pegel): bleibt auch nach einem Neustart richtig."""
        if self._name_fn is not None and self._raw is not None:
            return self._name_fn(self._raw) or super().name
        return super().name

    @property
    def native_value(self) -> Any:
        return self.truncate(self._extract(self._raw))

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        attrs: dict[str, Any] = {}
        if self._attributes_fn is not None:
            attrs.update(self._attributes_fn(self._raw))
        if isinstance(self._raw, str) and len(self._raw) > MAX_STATE_LENGTH:
            attrs["volltext"] = self._raw
        return attrs or None


class ResqioLastMessageSensor(ResqioDiagnosticEntity, SensorEntity):
    """Zeitpunkt der letzten Nachricht dieser Wehr. Zeigt, ob wirklich Daten ankommen."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, hub: ResqioHub, slug: str) -> None:
        super().__init__(hub, slug, "last_message", "last_message")

    @property
    def native_value(self) -> datetime | None:
        return self._hub.last_message_at.get(self._slug)


class ResqioReconnectSensor(ResqioDiagnosticEntity, SensorEntity):
    """Wie oft die Verbindung seit dem Start neu aufgebaut wurde. Viele Werte deuten auf ein instabiles Netz."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_registry_enabled_default = False

    def __init__(self, hub: ResqioHub, slug: str) -> None:
        super().__init__(hub, slug, "reconnects", "reconnects")

    @property
    def native_value(self) -> int:
        return self._hub.reconnect_count


def _build(hub: ResqioHub, slug: str, key: str, kind: Kind, ident: str) -> list[Entity]:
    reading = hub.reading(slug, key)
    value = reading.value if reading is not None else None

    match kind:
        case Kind.ALARM_STATE:
            return [ResqioSensor(hub, slug, key, _alarm_status, translation_key="alarm_status", icon="mdi:fire-truck")]

        case Kind.ALARM_ACTIVE:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("keyword"),
                    field="keyword",
                    translation_key="keyword",
                    icon="mdi:alert-outline",
                ),
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("category"),
                    field="category",
                    translation_key="category",
                    icon="mdi:tag-outline",
                ),
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("alarm_time"),
                    field="alarm_time",
                    translation_key="alarm_time",
                    device_class=SensorDeviceClass.TIMESTAMP,
                ),
            ]

        case Kind.ALARM_LAST:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("keyword"),
                    field="keyword",
                    translation_key="last_keyword",
                    icon="mdi:history",
                ),
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("category"),
                    field="category",
                    translation_key="last_category",
                    icon="mdi:tag-outline",
                ),
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("text"),
                    field="text",
                    translation_key="last_text",
                    icon="mdi:text-box-outline",
                ),
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("alarm_time"),
                    field="alarm_time",
                    translation_key="last_alarm_time",
                    device_class=SensorDeviceClass.TIMESTAMP,
                ),
            ]

        case Kind.ALARM_VEHICLES_ALERTED:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("count"),
                    translation_key="vehicles_alerted",
                    state_class=SensorStateClass.MEASUREMENT,
                    attributes=lambda value: {"fahrzeuge": value.get("names", [])} if isinstance(value, dict) else {},
                    icon="mdi:fire-truck",
                )
            ]

        case Kind.DEADLINE:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _identity,
                    translation_key=f"deadline_{ident}",
                    state_class=SensorStateClass.MEASUREMENT,
                    icon="mdi:calendar-alert",
                )
            ]

        case Kind.ALARM_LOCATION:
            return [ResqioSensor(hub, slug, key, _identity, translation_key="location", icon="mdi:map-marker")]

        case Kind.ALARM_TEXT:
            return [ResqioSensor(hub, slug, key, _identity, translation_key="alarm_text", icon="mdi:text-box-outline")]

        case Kind.ALARM_VEHICLE_COUNT:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _identity,
                    translation_key="vehicles_out",
                    state_class=SensorStateClass.MEASUREMENT,
                    icon="mdi:fire-truck",
                )
            ]

        case Kind.VEHICLE_FMS:
            display = (value.name if isinstance(value, FmsValue) and value.name else None) or ident
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _fms_label,
                    translation_key="vehicle_fms",
                    vehicle=(ident, vehicle_label(hub, slug, ident) if display == ident else display),
                    attributes=lambda v: {"fms": v.fms, "fahrzeug": v.name} if isinstance(v, FmsValue) else {},
                    icon="mdi:car-emergency",
                )
            ]

        case Kind.VEHICLE_LAST:
            label = (ident, vehicle_label(hub, slug, ident))
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("keyword"),
                    field="keyword",
                    translation_key="vehicle_last_keyword",
                    vehicle=label,
                    icon="mdi:history",
                ),
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _field("alarm_time"),
                    field="alarm_time",
                    translation_key="vehicle_last_time",
                    vehicle=label,
                    device_class=SensorDeviceClass.TIMESTAMP,
                ),
            ]

        case Kind.PERSONNEL if ident in PERSONNEL_METRICS:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _identity,
                    translation_key=f"personnel_{ident}",
                    state_class=SensorStateClass.MEASUREMENT,
                    icon="mdi:account-group",
                )
            ]

        case Kind.MAINTENANCE_TOTAL:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _identity,
                    translation_key="maintenance_open_total",
                    state_class=SensorStateClass.MEASUREMENT,
                    icon="mdi:wrench-clock",
                )
            ]

        case Kind.MAINTENANCE_CATEGORY:
            # Keine Einzelwerte je Kategorie: nur die Gesamtzahl wird angezeigt.
            return []

        case Kind.EVENT_NEXT:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _title,
                    translation_key="events_next",
                    attributes=lambda v: jsonable(v) if isinstance(v, dict) else {},
                    icon="mdi:calendar-star",
                )
            ]

        case Kind.DEFECTS_TOTAL:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _identity,
                    translation_key="defects_open_total",
                    state_class=SensorStateClass.MEASUREMENT,
                    icon="mdi:alert-circle-outline",
                )
            ]

        case Kind.DEFECTS_CATEGORY:
            category = value.get("name") if isinstance(value, dict) and value.get("name") else ident
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _named_count,
                    name=f"Mängel offen: {category}",
                    name_fn=lambda v, i=ident: f"Mängel offen: {v.get('name') or i}" if isinstance(v, dict) else None,
                    state_class=SensorStateClass.MEASUREMENT,
                    attributes=lambda _v, c=category: {"kategorie": c, "kategorie_id": ident},
                    icon="mdi:alert-circle-outline",
                )
            ]

        case Kind.DEFECTS_SEVERITY:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _identity,
                    name=f"Mängel offen: {ident.capitalize()}",
                    state_class=SensorStateClass.MEASUREMENT,
                    attributes=lambda _v: {"schweregrad": ident},
                    icon="mdi:alert-octagon-outline",
                )
            ]

        case Kind.GAUGE:
            name = value.get("name") if isinstance(value, dict) and value.get("name") else humanize_slug(ident)
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _gauge_value,
                    name=f"Pegel {name}",
                    name_fn=lambda v, i=ident: (
                        f"Pegel {v.get('name') or humanize_slug(i)}" if isinstance(v, dict) else None
                    ),
                    enabled_default=False,
                    state_class=SensorStateClass.MEASUREMENT,
                    attributes=lambda v: {
                        "einheit": v.get("unit") if isinstance(v, dict) else None,
                        "gemessen_am": jsonable(v.get("measured_at")) if isinstance(v, dict) else None,
                    },
                    icon="mdi:waves",
                )
            ]

        case Kind.NEWS_LATEST:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _news_title,
                    translation_key="news_latest",
                    enabled_default=False,
                    attributes=lambda v: {"meldungen": jsonable(v)} if isinstance(v, list) else {},
                    icon="mdi:newspaper-variant-outline",
                )
            ]

        case Kind.EVENT_UPCOMING:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _as_count,
                    translation_key="events_upcoming",
                    enabled_default=False,
                    state_class=SensorStateClass.MEASUREMENT,
                    attributes=lambda v: {"veranstaltungen": jsonable(v)} if isinstance(v, list) else {},
                    icon="mdi:calendar-multiple",
                )
            ]

        case Kind.ROAD_CLOSURES:
            return [
                ResqioSensor(
                    hub,
                    slug,
                    key,
                    _as_count,
                    translation_key="road_closures",
                    enabled_default=False,
                    state_class=SensorStateClass.MEASUREMENT,
                    attributes=lambda v: {"sperrungen": jsonable(v)} if isinstance(v, list) else {},
                    icon="mdi:road-variant",
                )
            ]
    return []


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    hub: ResqioHub = entry.runtime_data
    diagnostics: list[Entity] = [ResqioLastMessageSensor(hub, dept.slug) for dept in hub.settings.departments]
    diagnostics.append(ResqioReconnectSensor(hub, hub.settings.departments[0].slug))
    async_add_entities(diagnostics)
    await async_setup_dynamic(hass, entry, "sensor", async_add_entities, _build)
