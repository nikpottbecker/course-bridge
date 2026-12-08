"""Base entity."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import CourseBridgeCoordinator


class CourseBridgeEntity(CoordinatorEntity[CourseBridgeCoordinator]):
    """An entity of one Moodle account."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: CourseBridgeCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Moodle (via Course Bridge)",
            entry_type=DeviceEntryType.SERVICE, configuration_url=coordinator.tools.m.url)
