"""Kalender mit den ausgewählten Abfuhrterminen."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import AwbConfigEntry
from .entity import AwbEntity
from .schedule import Collection


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AwbConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Kalender anlegen."""
    async_add_entities([AwbCalendar(entry.runtime_data, "abfuhrtermine")])


def _to_event(item: Collection) -> CalendarEvent:
    return CalendarEvent(
        start=item.start,
        end=item.end,
        summary=item.type,
        location=item.location or None,
    )


class AwbCalendar(AwbEntity, CalendarEntity):
    """Kalender eines Leerungsorts."""

    @property
    def event(self) -> CalendarEvent | None:
        """Laufender oder nächster Termin."""
        now = dt_util.now()
        events = map(_to_event, self.coordinator.selected)
        return next((e for e in events if e.end_datetime_local > now), None)

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Termine im Zeitraum."""
        return [
            event
            for event in map(_to_event, self.coordinator.selected)
            if event.start_datetime_local < end_date
            and event.end_datetime_local > start_date
        ]
