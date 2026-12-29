"""Sensor für die nächste Abholung."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import AwbConfigEntry
from .entity import AwbEntity
from .schedule import describe


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AwbConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensor anlegen."""
    async_add_entities(
        [AwbNextCollectionSensor(entry.runtime_data, "naechste_abholung")]
    )


class AwbNextCollectionSensor(AwbEntity, SensorEntity):
    """Zustand wie "Restabfall in 4 Tagen"."""

    @property
    def native_value(self) -> str | None:
        """Typ und Resttage."""
        today = dt_util.now().date()
        if not (items := self.coordinator.next_collections(today)):
            return None
        types = list(dict.fromkeys(c.type for c in items))
        return describe(types, (items[0].day - today).days)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Einzelwerte für Automationen."""
        today = dt_util.now().date()
        items = self.coordinator.next_collections(today)
        per_type: dict[str, str] = {}
        for item in self.coordinator.selected:
            if item.day >= today:
                per_type.setdefault(item.type, item.day.isoformat())
        types = list(dict.fromkeys(c.type for c in items))
        return {
            "tage": (items[0].day - today).days if items else None,
            "naechster_termin": items[0].day.isoformat() if items else None,
            "typ": " & ".join(types) or None,
            "typen": types,
            "termine_je_typ": per_type,
        }
