"""WebSocket API used by vacuum-stats-card."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
import voluptuous as vol

from .const import CONF_VACUUM, DOMAIN


@callback
def async_register(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_entries)
    websocket_api.async_register_command(hass, ws_data)
    websocket_api.async_register_command(hass, ws_timeline)


def _loaded_entries(hass: HomeAssistant) -> list[Any]:
    return [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/entries"})
@callback
def ws_entries(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """List configured vacuums."""
    connection.send_result(
        msg["id"],
        [{"entry_id": e.entry_id, "title": e.title, "vacuum": e.runtime_data.vacuum} for e in _loaded_entries(hass)],
    )


def _find_entry(hass: HomeAssistant, msg: dict[str, Any]) -> Any:
    for entry in hass.config_entries.async_entries(DOMAIN):
        stored = entry.data[CONF_VACUUM]
        vacuum = er.async_resolve_entity_id(er.async_get(hass), stored) or stored
        if entry.entry_id == msg.get("entry_id") or vacuum == msg.get("vacuum"):
            return entry
    return None


def _loaded_coordinator(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> Any:
    """The entry's coordinator, or None after sending the error."""
    entry = _find_entry(hass, msg)
    if entry is None:
        connection.send_error(msg["id"], "not_found", "No Vacuum Stats entry for this vacuum")
        return None
    if entry.state is not ConfigEntryState.LOADED:
        # Starting up or retrying: the card falls back to history and asks again later.
        connection.send_error(msg["id"], "not_ready", "Vacuum Stats is not loaded yet")
        return None
    return entry.runtime_data


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/data",
        vol.Exclusive("entry_id", "target"): str,
        vol.Exclusive("vacuum", "target"): str,
    }
)
@websocket_api.async_response
async def ws_data(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Sessions and day buckets for one vacuum, in the card's StatsResult shape, up to now.

    `entities` tells the card which entities the integration uses (including the energy and
    power sensors chosen in its settings), so its live status line can show the dock's power.
    """
    if coordinator := _loaded_coordinator(hass, connection, msg):
        result = await coordinator.async_export_live()
        connection.send_result(msg["id"], {**result, "entities": coordinator.roles()})


def _valid_date(value: Any) -> str:
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as err:
        raise vol.Invalid("date must be YYYY-MM-DD") from err


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timeline",
        vol.Exclusive("entry_id", "target"): str,
        vol.Exclusive("vacuum", "target"): str,
        vol.Required("date"): _valid_date,
    }
)
@websocket_api.async_response
async def ws_timeline(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Power and activity of one local day (the card's TimelineData), or null if there is none."""
    if coordinator := _loaded_coordinator(hass, connection, msg):
        connection.send_result(msg["id"], await coordinator.async_timeline(msg["date"]))
