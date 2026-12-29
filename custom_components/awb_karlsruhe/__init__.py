"""Abfuhrtermine des AWB Landkreis Karlsruhe."""

from __future__ import annotations

from datetime import datetime

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import async_track_time_change

from .api import AwbClient, create_ssl_context
from .coordinator import AwbConfigEntry, AwbCoordinator, history_store

PLATFORMS = [Platform.CALENDAR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: AwbConfigEntry) -> bool:
    """Eintrag einrichten."""
    ssl_context = await hass.async_add_executor_job(create_ssl_context)
    client = AwbClient(async_create_clientsession(hass), ssl_context)
    coordinator = AwbCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    @callback
    def _new_day(_now: datetime) -> None:
        coordinator.async_update_listeners()

    # "in 2 Tagen" muss um Mitternacht zu "morgen" werden, auch ohne neuen Abruf.
    entry.async_on_unload(
        async_track_time_change(hass, _new_day, hour=0, minute=0, second=0)
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AwbConfigEntry) -> bool:
    """Eintrag entladen."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: AwbConfigEntry) -> None:
    """Gespeicherte Termine löschen."""
    await history_store(hass, entry.entry_id).async_remove()
