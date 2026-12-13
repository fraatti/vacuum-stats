"""Entities are found on the vacuum's device and on devices linked via it (the dock)."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vacuum_stats.discovery import discover_roles


async def test_finds_entities_on_the_dock_by_translation_key(recorder_mock: Any, hass: HomeAssistant) -> None:
    roborock = MockConfigEntry(domain="roborock", entry_id="rr")
    roborock.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    robot = dev_reg.async_get_or_create(config_entry_id=roborock.entry_id, identifiers={("roborock", "robot")})
    dock = dev_reg.async_get_or_create(
        config_entry_id=roborock.entry_id, identifiers={("roborock", "dock")}, via_device=("roborock", "robot")
    )
    ent_reg.async_get_or_create(
        "vacuum", "roborock", "v", device_id=robot.id, suggested_object_id="robo", config_entry=roborock
    )
    ent_reg.async_get_or_create(
        "sensor",
        "roborock",
        "s",
        device_id=robot.id,
        suggested_object_id="robo_state",
        translation_key="status",
        config_entry=roborock,
    )
    drying = ent_reg.async_get_or_create(
        "sensor",
        "roborock",
        "d",
        device_id=dock.id,
        suggested_object_id="dock_left",
        translation_key="mop_drying_remaining_time",
        config_entry=roborock,
    )
    roles = discover_roles(hass, "vacuum.robo")
    assert roles["status"] == "sensor.robo_state"
    assert roles["drying"] == drying.entity_id


async def test_finds_the_dock_by_name_when_not_linked_and_before_states_exist(
    recorder_mock: Any, hass: HomeAssistant
) -> None:
    """Roborock's dock device has no "via" link; at startup there are no states yet either."""
    roborock = MockConfigEntry(domain="roborock")
    roborock.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    robot = dev_reg.async_get_or_create(
        config_entry_id=roborock.entry_id, identifiers={("roborock", "robot")}, name="Saros 20"
    )
    dock = dev_reg.async_get_or_create(
        config_entry_id=roborock.entry_id, identifiers={("roborock", "dock")}, name="Saros 20 Dock"
    )
    other = dev_reg.async_get_or_create(
        config_entry_id=roborock.entry_id, identifiers={("roborock", "q7")}, name="Q7 Dock"
    )
    ent_reg.async_get_or_create(
        "vacuum", "roborock", "v", device_id=robot.id, suggested_object_id="saros_20", config_entry=roborock
    )
    for uid, dev, obj in (("d1", dock, "saros_20_dock_mop_drying_remaining_time"), ("d2", other, "q7_dock_drying")):
        ent_reg.async_get_or_create(
            "sensor",
            "roborock",
            uid,
            device_id=dev.id,
            suggested_object_id=obj,
            translation_key="mop_drying_remaining_time",
            config_entry=roborock,
        )
    assert hass.states.async_all() == []
    assert discover_roles(hass, "vacuum.saros_20")["drying"] == "sensor.saros_20_dock_mop_drying_remaining_time"
