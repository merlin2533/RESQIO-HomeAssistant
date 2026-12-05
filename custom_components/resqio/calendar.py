"""Kalender: Veranstaltungen, Reservierungen je Fahrzeug und Summe der Wehr.

Quelle sind Listen-Topics (hoechstens 20 Eintraege). Je Wehr getrennt, keine Mischung.
Reservierungen zeigen nur den Zeitraum; Namen und Zweck gibt es nicht.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import ResqioEntity, async_setup_dynamic
from .hub import ResqioHub
from .parsing import FmsValue, Kind, humanize_slug


def _vehicle_label_for(hub: ResqioHub, slug: str, key: str, vehicle_id: str) -> str:
    """Fahrzeugname aus den Reservierungsdaten, sonst aus dem Fahrzeugstatus, sonst die Kennung."""
    reading = hub.reading(slug, key)
    raw = reading.value if reading is not None else None
    if isinstance(raw, dict) and raw.get("name"):
        return str(raw["name"])
    fms = hub.reading(slug, f"vehicles/{vehicle_id}/fms")
    if fms is not None and isinstance(fms.value, FmsValue) and fms.value.name:
        return fms.value.name
    return humanize_slug(vehicle_id)


class ResqioCalendar(ResqioEntity, CalendarEntity):
    def __init__(
        self,
        hub: ResqioHub,
        slug: str,
        key: str,
        kind: Kind,
        *,
        translation_key: str | None = None,
        name: str | None = None,
        vehicle_id: str | None = None,
    ) -> None:
        super().__init__(
            hub,
            slug,
            key,
            translation_key=translation_key,
            name=name,
            vehicle=(vehicle_id, _vehicle_label_for(hub, slug, key, vehicle_id)) if vehicle_id else None,
        )
        self._kind = kind
        self._vehicle_id = vehicle_id
        self._attr_icon = "mdi:calendar-clock"

    @property
    def name(self) -> str | None:
        """Je Fahrzeug: Name aus den Reservierungsdaten, sonst aus dem Fahrzeugstatus, sonst die Kennung."""
        if self._kind is not Kind.RESERVATIONS_VEHICLE or self._vehicle_id is None:
            return super().name
        return "Reservierungen"

    def _vehicle_label(self) -> str:
        raw = self._raw
        if isinstance(raw, dict) and raw.get("name"):
            return str(raw["name"])
        fms = self._hub.reading(self._slug, f"vehicles/{self._vehicle_id}/fms")
        if fms is not None and isinstance(fms.value, FmsValue) and fms.value.name:
            return fms.value.name
        return humanize_slug(self._vehicle_id or "")

    @callback
    def _handle_update(self, slug: str | None, key: str | None) -> None:
        # Der Fahrzeugname kann aus dem Statusthema stammen; dann auch dessen Aenderungen beachten.
        if self._vehicle_id is not None and slug == self._slug and key == f"vehicles/{self._vehicle_id}/fms":
            self.async_write_ha_state()
            return
        super()._handle_update(slug, key)

    def _events(self) -> list[CalendarEvent]:
        return self._events_of(self._raw, self._kind)

    def _events_of(self, raw: Any, kind: Kind) -> list[CalendarEvent]:
        if isinstance(raw, dict):
            raw = raw.get("items")
        if not isinstance(raw, list):
            return []
        events: list[CalendarEvent] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            start: datetime | None = item.get("start")
            end: datetime | None = item.get("end")
            if start is None or end is None:
                continue
            if kind is Kind.EXERCISES_UPCOMING:
                summary = item.get("title") or "Übung"
                location = item.get("location")
            elif kind is Kind.EVENT_UPCOMING:
                summary = item.get("title") or "Veranstaltung"
                location = item.get("location")
            else:
                summary = "Reservierung"
                location = None
            events.append(CalendarEvent(summary=summary, start=start, end=end, location=location))
        return events

    @property
    def event(self) -> CalendarEvent | None:
        now = dt_util.utcnow()
        upcoming = [event for event in self._events() if event.end >= now]
        return min(upcoming, key=lambda event: event.start) if upcoming else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        return [event for event in self._events() if event.start < end_date and event.end > start_date]


class ResqioSummaryCalendar(ResqioCalendar):
    """Alle Termine der Wehr in einem Kalender: Veranstaltungen, Übungen und Reservierungen.

    Haengt unter dem Schluessel der Veranstaltungen (Feld `summary`), damit die Wiederherstellung
    aus der Entity-Registry ihn zusammen mit den anderen Kalendern anlegt.
    """

    _SOURCES: tuple[tuple[str, Kind], ...] = (
        ("events/upcoming", Kind.EVENT_UPCOMING),
        ("exercises/upcoming", Kind.EXERCISES_UPCOMING),
        ("reservations/all", Kind.RESERVATIONS_ALL),
    )

    def __init__(self, hub: ResqioHub, slug: str) -> None:
        super().__init__(hub, slug, "events/upcoming", Kind.EVENT_UPCOMING, translation_key="summary_calendar")
        self._attr_unique_id = "|".join([hub.base_id, slug, "events/upcoming", "summary"])

    @property
    def available(self) -> bool:
        return self._hub.connected and any(self._hub.reading(self._slug, key) is not None for key, _ in self._SOURCES)

    @callback
    def _handle_update(self, slug: str | None, key: str | None) -> None:
        if slug is None or (slug == self._slug and key in {k for k, _ in self._SOURCES}):
            self.async_write_ha_state()

    def _events(self) -> list[CalendarEvent]:
        events: list[CalendarEvent] = []
        for key, kind in self._SOURCES:
            reading = self._hub.reading(self._slug, key)
            if reading is not None:
                events.extend(self._events_of(reading.value, kind))
        return events


def _build(hub: ResqioHub, slug: str, key: str, kind: Kind, ident: str) -> list[Entity]:
    if kind is Kind.EVENT_UPCOMING:
        return [
            ResqioCalendar(hub, slug, key, kind, translation_key="events_calendar"),
            ResqioSummaryCalendar(hub, slug),
        ]
    if kind is Kind.EXERCISES_UPCOMING:
        return [
            ResqioCalendar(hub, slug, key, kind, translation_key="exercises_calendar"),
            ResqioSummaryCalendar(hub, slug),
        ]
    if kind is Kind.RESERVATIONS_ALL:
        return [
            ResqioCalendar(hub, slug, key, kind, translation_key="reservations_all"),
            ResqioSummaryCalendar(hub, slug),
        ]
    if kind is Kind.RESERVATIONS_VEHICLE:
        return [ResqioCalendar(hub, slug, key, kind, vehicle_id=ident)]
    return []


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    await async_setup_dynamic(hass, entry, "calendar", async_add_entities, _build)
