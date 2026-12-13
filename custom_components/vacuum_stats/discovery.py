"""Find the vacuum's related entities (Roborock first, generic fallback)."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DEVICE_ROLES


@dataclass(frozen=True)
class Matcher:
    domain: str
    keys: tuple[str, ...]
    suffixes: tuple[str, ...]
    device_class: str | None = None


MATCHERS: dict[str, Matcher] = {
    "status": Matcher("sensor", ("status",), ("_status",)),
    "battery": Matcher("sensor", ("battery",), ("_battery",), "battery"),
    "area": Matcher("sensor", ("cleaning_area",), ("_cleaning_area",)),
    "cleaningTime": Matcher("sensor", ("cleaning_time",), ("_cleaning_time",)),
    "mopAttached": Matcher("binary_sensor", ("mop_attached",), ("_mop_attached",)),
    "cleaningMode": Matcher("select", ("cleaning_mode",), ("_cleaning_mode",)),
    "drying": Matcher("sensor", ("mop_drying_remaining_time",), ("_mop_drying_remaining_time",)),
    "map": Matcher("select", ("selected_map",), ("_selected_map",)),
    "error": Matcher("sensor", ("vacuum_error",), ("_vacuum_error",)),
}


def _candidates(hass: HomeAssistant, vacuum: str) -> list[er.RegistryEntry | str]:
    """Entities that may belong to the vacuum: from the registry first, so it works at startup too.

    The vacuum's own device; devices of the same integration entry that are linked "via" it or
    named after it (Roborock's "Saros 20 Dock" has no via link); entities of that entry named
    after the vacuum; and, for vacuums without registry entries, states named after it.
    """
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    out: dict[str, er.RegistryEntry | str] = {}
    prefix = vacuum.split(".", 1)[1] + "_"
    entry = ent_reg.async_get(vacuum)
    if entry and entry.device_id:
        devices = {entry.device_id}
        robot = dev_reg.async_get(entry.device_id)
        robot_name = (robot.name_by_user or robot.name or "") if robot else ""
        if entry.config_entry_id:
            for d in dr.async_entries_for_config_entry(dev_reg, entry.config_entry_id):
                name = d.name_by_user or d.name or ""
                if d.via_device_id == entry.device_id or (robot_name and name.startswith(robot_name + " ")):
                    devices.add(d.id)
        for device_id in devices:
            for e in er.async_entries_for_device(ent_reg, device_id):
                out[e.entity_id] = e
    if entry and entry.config_entry_id:
        for e in er.async_entries_for_config_entry(ent_reg, entry.config_entry_id):
            if e.entity_id.split(".", 1)[1].startswith(prefix):
                out.setdefault(e.entity_id, e)
    for state in hass.states.async_all():
        if state.object_id.startswith(prefix) and state.entity_id not in out:
            out[state.entity_id] = state.entity_id
    return [out[k] for k in sorted(out)]


def discover_roles(hass: HomeAssistant, vacuum: str) -> dict[str, str]:
    """Role → entity id for everything that could be found."""
    found: dict[str, str] = {}
    cands = _candidates(hass, vacuum)
    for role in DEVICE_ROLES:
        m = MATCHERS[role]
        in_domain = [c for c in cands if (c if isinstance(c, str) else c.entity_id).startswith(m.domain + ".")]
        hit = None
        for c in in_domain:
            if not isinstance(c, str) and c.translation_key in m.keys and not c.disabled_by:
                hit = c.entity_id
                break
        if hit is None and m.device_class:
            for c in in_domain:
                eid = c if isinstance(c, str) else c.entity_id
                st = hass.states.get(eid)
                if st and st.attributes.get("device_class") == m.device_class:
                    hit = eid
                    break
        if hit is None:
            for c in in_domain:
                eid = c if isinstance(c, str) else c.entity_id
                if any(eid.endswith(s) for s in m.suffixes) and "_total_" not in eid:
                    hit = eid
                    break
        if hit:
            found[role] = hit
    return found
