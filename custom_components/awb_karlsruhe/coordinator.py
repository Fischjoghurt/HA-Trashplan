"""Abruf und Speicherung der Termine."""

from __future__ import annotations

from datetime import date
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import Address, AwbClient, AwbError
from .const import (
    CONF_CALENDAR_URL,
    CONF_CITY,
    CONF_HOUSE_NUMBER,
    CONF_STREET,
    CONF_SUFFIX,
    CONF_TYPES,
    DOMAIN,
    UPDATE_INTERVAL,
)
from .schedule import Collection, apply_settings, merge

_LOGGER = logging.getLogger(__name__)

type AwbConfigEntry = ConfigEntry[AwbCoordinator]


def history_store(hass: HomeAssistant, entry_id: str) -> Store[list[dict[str, str]]]:
    """Speicher für bekannte Termine eines Eintrags."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}")


class AwbCoordinator(DataUpdateCoordinator[list[Collection]]):
    """Hält alle bekannten Termine, vergangene wie kommende."""

    config_entry: AwbConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: AwbConfigEntry, client: AwbClient
    ) -> None:
        """Koordinator anlegen."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self._client = client
        self._store = history_store(hass, entry.entry_id)
        self._known: list[Collection] = []

    async def _async_setup(self) -> None:
        self._known = [
            Collection.from_dict(item) for item in await self._store.async_load() or []
        ]

    async def _async_update_data(self) -> list[Collection]:
        try:
            fetched = await self._fetch()
        except AwbError as err:
            raise UpdateFailed(str(err)) from err
        merged = merge(self._known, fetched, dt_util.now().date())
        if merged != self._known:
            self._known = merged
            await self._store.async_save([c.as_dict() for c in merged])
        return merged

    async def _fetch(self) -> list[Collection]:
        data = self.config_entry.data
        try:
            if fetched := await self._client.get_collections(data[CONF_CALENDAR_URL]):
                return fetched
        except AwbError as err:
            _LOGGER.debug("Kalenderlink unbrauchbar, wird erneuert: %s", err)
        url = await self._client.get_calendar_url(
            Address(
                data[CONF_CITY],
                data[CONF_STREET],
                data[CONF_HOUSE_NUMBER],
                data[CONF_SUFFIX],
            )
        )
        fetched = await self._client.get_collections(url)
        if url != data[CONF_CALENDAR_URL]:
            self.hass.config_entries.async_update_entry(
                self.config_entry, data={**data, CONF_CALENDAR_URL: url}
            )
        return fetched

    @property
    def selected(self) -> list[Collection]:
        """Termine nach Auswahl und Rhythmus des Nutzers."""
        return apply_settings(self.data, self.config_entry.options[CONF_TYPES])

    def next_collections(self, today: date) -> list[Collection]:
        """Alle Termine des nächsten Abholtags."""
        upcoming = [c for c in self.selected if c.day >= today]
        return [c for c in upcoming if c.day == upcoming[0].day]
