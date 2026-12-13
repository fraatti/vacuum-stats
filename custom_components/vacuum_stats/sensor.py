"""Sensors with long-term statistics for Vacuum Stats."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    UnitOfArea,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, ENERGY_ACTIVITIES, SESSION_TYPES
from .coordinator import VacuumStatsConfigEntry, VacuumStatsCoordinator, ts_to_dt

AREA_CLASS = getattr(SensorDeviceClass, "AREA", None)


@dataclass(frozen=True, kw_only=True)
class StatsSensorDescription(SensorEntityDescription):
    value: Callable[[dict[str, Any]], Any]
    needs_energy: bool = False


def _last(key: str) -> Callable[[dict[str, Any]], Any]:
    return lambda d: (d["last_session"] or {}).get(key)


def _last_energy(d: dict[str, Any]) -> float | None:
    s = d["last_session"]
    return s["energyWh"]["total"] if s and s.get("energyWh") else None


SENSORS: tuple[StatsSensorDescription, ...] = (
    StatsSensorDescription(
        key="sessions",
        translation_key="sessions",
        state_class=SensorStateClass.TOTAL,
        value=lambda d: d["totals"]["sessions"],
    ),
    StatsSensorDescription(
        key="cleaning_time",
        translation_key="cleaning_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=1,
        value=lambda d: round(d["totals"]["cleaning_h"], 3),
    ),
    StatsSensorDescription(
        key="cleaning_area",
        translation_key="cleaning_area",
        device_class=AREA_CLASS,
        native_unit_of_measurement=UnitOfArea.SQUARE_METERS,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=1,
        value=lambda d: round(d["totals"]["area_m2"], 2),
    ),
    StatsSensorDescription(
        key="energy",
        translation_key="energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        needs_energy=True,
        value=lambda d: round(d["totals"]["energy_wh"]["total"] / 1000, 4),
    ),
    *(
        StatsSensorDescription(
            key=f"energy_{activity}",
            translation_key=f"energy_{activity}",
            device_class=SensorDeviceClass.ENERGY,
            native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            state_class=SensorStateClass.TOTAL,
            suggested_display_precision=2,
            needs_energy=True,
            entity_registry_enabled_default=activity in ("standby", "drying"),
            value=lambda d, a=activity: round(d["totals"]["energy_wh"].get(a, 0.0) / 1000, 4),
        )
        for activity in ENERGY_ACTIVITIES
    ),
    StatsSensorDescription(
        key="standby_power",
        translation_key="standby_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        needs_energy=True,
        value=lambda d: d["standby_w"],
    ),
    StatsSensorDescription(
        key="last_session_end",
        translation_key="last_session_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda d: ts_to_dt((d["last_session"] or {}).get("runEnd")),
    ),
    StatsSensorDescription(
        key="last_session_type",
        translation_key="last_session_type",
        device_class=SensorDeviceClass.ENUM,
        options=SESSION_TYPES,
        value=_last("type"),
    ),
    StatsSensorDescription(
        key="last_session_duration",
        translation_key="last_session_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value=_last("durationMin"),
    ),
    StatsSensorDescription(
        key="last_session_area",
        translation_key="last_session_area",
        device_class=AREA_CLASS,
        native_unit_of_measurement=UnitOfArea.SQUARE_METERS,
        suggested_display_precision=1,
        value=_last("areaM2"),
    ),
    StatsSensorDescription(
        key="last_session_energy",
        translation_key="last_session_energy",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        suggested_display_precision=0,
        needs_energy=True,
        value=_last_energy,
    ),
    StatsSensorDescription(
        key="last_session_battery_used",
        translation_key="last_session_battery_used",
        native_unit_of_measurement=PERCENTAGE,
        value=_last("batteryUsedPct"),
    ),
    StatsSensorDescription(
        key="charge_energy_per_percent",
        translation_key="charge_energy_per_percent",
        native_unit_of_measurement="Wh/%",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        needs_energy=True,
        value=lambda d: d["learned"]["chargeWhPerPct"],
    ),
    StatsSensorDescription(
        key="charge_time_per_percent",
        translation_key="charge_time_per_percent",
        native_unit_of_measurement="min/%",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value=lambda d: d["learned"]["chargeMinPerPct"],
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VacuumStatsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    roles = coordinator.roles()
    has_energy = "energy" in roles or "power" in roles
    async_add_entities(VacuumStatsSensor(coordinator, desc) for desc in SENSORS if has_energy or not desc.needs_energy)


class VacuumStatsSensor(CoordinatorEntity[VacuumStatsCoordinator], SensorEntity):
    _attr_has_entity_name = True
    entity_description: StatsSensorDescription

    def __init__(self, coordinator: VacuumStatsCoordinator, description: StatsSensorDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"{entry.title} Stats",
            manufacturer="Vacuum Stats",
            model="Statistics",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> float | int | str | datetime | None:
        if not self.coordinator.data:
            return None
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key != "sessions" or not self.coordinator.data:
            return None
        return {
            "vacuum": self.coordinator.vacuum,
            "history_days": self.coordinator.history_days(),
        }
