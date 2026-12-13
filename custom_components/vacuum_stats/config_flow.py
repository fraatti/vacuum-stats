"""Config flow for Vacuum Stats."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, selector
import voluptuous as vol

from .const import (
    CONF_ENERGY,
    CONF_POWER,
    CONF_TIMELINE_DAYS,
    CONF_VACUUM,
    DEFAULT_TIMELINE_DAYS,
    DOMAIN,
    ROLE_OPTION,
)
from .discovery import discover_roles

ROLE_DOMAIN = {
    "status": "sensor",
    "battery": "sensor",
    "area": "sensor",
    "cleaningTime": "sensor",
    "mopAttached": "binary_sensor",
    "cleaningMode": "select",
    "drying": "sensor",
    "map": "select",
    "error": "sensor",
}


def _registry_id(hass: HomeAssistant, entity_id: str) -> str:
    """The entity-registry id when the entity has one, so renames do not break the entry."""
    entry = er.async_get(hass).async_get(entity_id)
    return entry.id if entry else entity_id


def _entity_id(hass: HomeAssistant, value: str | None) -> str | None:
    if not value:
        return None
    return er.async_resolve_entity_id(er.async_get(hass), value) or value


def _energy_schema(defaults: dict[str, Any]) -> dict[Any, Any]:
    def opt(key: str) -> vol.Optional:
        return vol.Optional(key, description={"suggested_value": defaults.get(key)})

    return {
        opt(CONF_ENERGY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.ENERGY)
        ),
        opt(CONF_POWER): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.POWER)
        ),
    }


class VacuumStatsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Pick the vacuum and, optionally, the sensors measuring its dock's outlet."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            vacuum = user_input[CONF_VACUUM]
            vacuum_id = _registry_id(self.hass, vacuum)
            await self.async_set_unique_id(vacuum_id)
            self._abort_if_unique_id_configured()
            state = self.hass.states.get(vacuum)
            title = state.name if state else vacuum
            data = {CONF_VACUUM: vacuum_id}
            for key in (CONF_ENERGY, CONF_POWER):
                if user_input.get(key):
                    data[key] = _registry_id(self.hass, user_input[key])
            return self.async_create_entry(title=title, data=data)

        schema = vol.Schema(
            {
                vol.Required(CONF_VACUUM): selector.EntitySelector(selector.EntitySelectorConfig(domain="vacuum")),
                **_energy_schema({}),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return VacuumStatsOptionsFlow()


class VacuumStatsOptionsFlow(OptionsFlow):
    """Change the energy sensors and the detected entities.

    Only changes are stored: a role left as detected keeps following detection, a
    cleared detected role is stored as "" (switched off), a chosen entity overrides.
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        hass = self.hass
        vacuum = _entity_id(hass, entry.data[CONF_VACUUM]) or entry.data[CONF_VACUUM]
        discovered = discover_roles(hass, vacuum)
        current = {**entry.data, **entry.options}

        if user_input is not None:
            options: dict[str, Any] = {}
            for key in (CONF_ENERGY, CONF_POWER):
                value = user_input.get(key)
                options[key] = _registry_id(hass, value) if value else ""
            options[CONF_TIMELINE_DAYS] = int(user_input.get(CONF_TIMELINE_DAYS, DEFAULT_TIMELINE_DAYS))
            for role, key in ROLE_OPTION.items():
                value = user_input.get(key) or ""
                if value == (discovered.get(role) or ""):
                    continue  # as detected: keep following detection
                options[key] = _registry_id(hass, value) if value else ""
            return self.async_create_entry(data=options)

        defaults = {k: _entity_id(hass, current.get(k)) for k in (CONF_ENERGY, CONF_POWER)}
        fields = _energy_schema(defaults)
        keep = int(current.get(CONF_TIMELINE_DAYS, DEFAULT_TIMELINE_DAYS))
        fields[vol.Optional(CONF_TIMELINE_DAYS, default=keep)] = selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=7, max=3650, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="d"
            )
        )
        for role, key in ROLE_OPTION.items():
            value = _entity_id(hass, current[key]) if key in current else discovered.get(role)
            fields[vol.Optional(key, description={"suggested_value": value or None})] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=ROLE_DOMAIN[role])
            )
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))
