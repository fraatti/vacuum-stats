"""Button that rebuilds the statistics from the recorder."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import VacuumStatsConfigEntry, VacuumStatsCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VacuumStatsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([RebuildButton(entry.runtime_data)])


class RebuildButton(ButtonEntity):
    """Recomputes everything the recorder still has; older stored statistics stay."""

    _attr_has_entity_name = True
    _attr_translation_key = "rebuild"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: VacuumStatsCoordinator) -> None:
        entry = coordinator.config_entry
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_rebuild"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"{entry.title} Stats",
            manufacturer="Vacuum Stats",
            model="Statistics",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_press(self) -> None:
        await self._coordinator.async_rebuild()
