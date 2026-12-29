"""Gemeinsame Basis der Entitäten."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AwbCoordinator


class AwbEntity(CoordinatorEntity[AwbCoordinator]):
    """Entität eines Leerungsorts."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: AwbCoordinator, key: str) -> None:
        """Entität anlegen."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="AWB Landkreis Karlsruhe",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://www.awb-landkreis-karlsruhe.de/2841344.html",
        )
