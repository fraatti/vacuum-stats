"""Vacuum Stats: robot vacuum usage and energy statistics."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.event import (
    async_track_entity_registry_updated_event,
    async_track_state_change_event,
)
from homeassistant.helpers.typing import ConfigType

from . import websocket
from .const import DOMAIN
from .coordinator import VacuumStatsConfigEntry, VacuumStatsCoordinator

PLATFORMS = [Platform.BUTTON, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    websocket.async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: VacuumStatsConfigEntry) -> bool:
    coordinator = VacuumStatsCoordinator(hass, entry)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    roles = coordinator.roles()
    watched = [eid for role, eid in roles.items() if role in ("vacuum", "status")]

    @callback
    def _changed(event: Event[EventStateChangedData]) -> None:
        coordinator.hass.async_create_task(coordinator.async_request_refresh())

    @callback
    def _renamed(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        # A renamed entity: reload so history is read and tracked under its new id.
        if event.data["action"] == "update" and "entity_id" in event.data.get("changes", {}):
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(async_track_state_change_event(hass, watched, _changed))
    entry.async_on_unload(async_track_entity_registry_updated_event(hass, list(set(roles.values())), _renamed))
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload(hass: HomeAssistant, entry: VacuumStatsConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: VacuumStatsConfigEntry) -> bool:
    # Write pending changes now, so a delayed save cannot recreate a removed entry's file.
    await entry.runtime_data.async_flush()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: VacuumStatsConfigEntry) -> None:
    """Delete the stored sessions when the entry is removed."""
    coordinator = VacuumStatsCoordinator(hass, entry)
    await coordinator.async_remove_store()
