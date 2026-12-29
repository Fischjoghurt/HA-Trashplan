"""Termine und Terminlogik (ohne Abhängigkeit zu Home Assistant)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class Collection:
    """Ein Abfuhrtermin; ganztägig (date) oder mit Uhrzeit (datetime)."""

    type: str
    start: date | datetime
    end: date | datetime
    location: str = ""

    @property
    def day(self) -> date:
        """Tag der Abholung."""
        return self.start.date() if isinstance(self.start, datetime) else self.start

    def as_dict(self) -> dict[str, str]:
        """Für die Speicherung umwandeln."""
        return {
            "type": self.type,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "location": self.location,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, str]) -> Collection:
        """Aus der Speicherung wiederherstellen."""
        return cls(
            data["type"],
            _parse_iso(data["start"]),
            _parse_iso(data["end"]),
            data["location"],
        )


def _parse_iso(value: str) -> date | datetime:
    return datetime.fromisoformat(value) if "T" in value else date.fromisoformat(value)


def sort_collections(items: Iterable[Collection]) -> list[Collection]:
    """Doppelte entfernen und nach Zeit sortieren (ganztägige zuerst)."""
    return sorted(set(items), key=lambda c: (c.day, c.start.isoformat(), c.type))


def merge(
    stored: Iterable[Collection], fetched: Iterable[Collection], today: date
) -> list[Collection]:
    """Vergangenes behalten, Zukünftiges durch den aktuellen Abruf ersetzen.

    Der Server liefert nur kommende Termine. Ohne die vergangenen ließe sich
    "jeder n-te Termin" nicht dauerhaft gleich abzählen.
    """
    return sort_collections([*(c for c in stored if c.day <= today), *fetched])


def days_of_type(items: Iterable[Collection], waste_type: str) -> list[date]:
    """Alle Abholtage eines Abfalltyps."""
    return sorted({c.day for c in items if c.type == waste_type})


def every_nth(days: list[date], interval: int, start: date | None) -> list[date]:
    """Jeden n-ten Tag ab dem Starttermin auswählen."""
    if interval <= 1 or not days:
        return days
    first = 0
    if start is not None:
        # Der Starttermin kann nachträglich verschoben worden sein (Feiertag).
        first = min(range(len(days)), key=lambda i: abs(days[i] - start))
    return days[first::interval]


def apply_settings(
    items: list[Collection], settings: Mapping[str, Mapping[str, Any]]
) -> list[Collection]:
    """Gewählte Abfalltypen im gewählten Rhythmus und mit eigenem Namen liefern."""
    allowed: set[tuple[str, date]] = set()
    for waste_type, config in settings.items():
        start = config.get("start")
        days = every_nth(
            days_of_type(items, waste_type),
            int(config.get("intervall", 1)),
            date.fromisoformat(start) if start else None,
        )
        allowed.update((waste_type, day) for day in days)
    return [
        replace(c, type=settings[c.type].get("name") or c.type)
        for c in items
        if (c.type, c.day) in allowed
    ]


def describe(types: list[str], days: int) -> str:
    """Sensorzustand, z. B. "Restabfall in 4 Tagen"."""
    when = {0: "heute", 1: "morgen"}.get(days, f"in {days} Tagen")
    return f"{' & '.join(types)} {when}"
