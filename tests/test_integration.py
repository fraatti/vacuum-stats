"""Integration tests: config flow, backfill from history, sensors, websocket, increments."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vacuum_stats.const import CONF_ENERGY, CONF_POWER, CONF_VACUUM, DOMAIN

ROLES = {
    "vacuum": "vacuum.saros_20",
    "status": "sensor.saros_20_status",
    "battery": "sensor.saros_20_battery",
    "area": "sensor.saros_20_cleaning_area",
    "cleaningTime": "sensor.saros_20_cleaning_time",
    "mopAttached": "binary_sensor.saros_20_mop_attached",
    "cleaningMode": "select.saros_20_cleaning_mode",
    "drying": "sensor.saros_20_dock_mop_drying_remaining_time",
    "map": "select.saros_20_selected_map",
    "error": "sensor.saros_20_vacuum_error",
}
ENERGY = "sensor.dock_plug_energy"
POWER = "sensor.dock_plug_power"
COORD = "custom_components.vacuum_stats.coordinator"


class Clock:
    def __init__(self, t: float) -> None:
        self.t = t

    def time(self) -> float:
        return self.t


def _fake_fetch(reference: dict[str, Any]):
    async def fetch(self, roles: dict[str, str], start: float, end: float) -> dict[str, list[tuple[float, str]]]:
        out = {}
        for role, eid in roles.items():
            pts = reference["states"].get(eid)
            if not pts:
                continue
            before = [p for p in pts if p[0] <= start]
            inside = [(p[0], p[1]) for p in pts if start < p[0] <= end]
            out[role] = ([(start, before[-1][1])] if before else []) + inside
        return out

    return fetch


def _set_states(hass: HomeAssistant, reference: dict[str, Any]) -> None:
    for eid in [*ROLES.values(), ENERGY, POWER]:
        last = reference["states"][eid][-1][1]
        attrs = {"device_class": "battery"} if eid.endswith("_battery") else {}
        hass.states.async_set(eid, last, attrs)


async def test_config_flow(recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]) -> None:
    _set_states(hass, reference)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    with patch("custom_components.vacuum_stats.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_VACUUM: "vacuum.saros_20", CONF_ENERGY: ENERGY, CONF_POWER: POWER}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_VACUUM: "vacuum.saros_20", CONF_ENERGY: ENERGY, CONF_POWER: POWER}

    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    again = await hass.config_entries.flow.async_configure(again["flow_id"], {CONF_VACUUM: "vacuum.saros_20"})
    assert again["type"] is FlowResultType.ABORT


@pytest.fixture
async def setup_entry(recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]):
    await hass.config.async_set_time_zone(reference["time_zone"])
    _set_states(hass, reference)
    end = datetime.fromisoformat(reference["range"]["end"].replace("Z", "+00:00")).timestamp()
    clock = Clock(end)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Saros 20",
        unique_id="vacuum.saros_20",
        data={CONF_VACUUM: "vacuum.saros_20", CONF_ENERGY: ENERGY, CONF_POWER: POWER},
    )
    entry.add_to_hass(hass)
    with (
        patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", _fake_fetch(reference)),
        patch(f"{COORD}.time", clock),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        yield entry, clock


def _num(hass: HomeAssistant, eid: str) -> float:
    return float(hass.states.get(eid).state)


async def test_backfill_sensors(hass: HomeAssistant, setup_entry: Any) -> None:
    entry, _ = setup_entry
    coord = entry.runtime_data
    assert coord.roles() == {**ROLES, "energy": ENERGY, "power": POWER}
    assert _num(hass, "sensor.saros_20_stats_cleanings") == 14
    assert _num(hass, "sensor.saros_20_stats_cleaning_time") == pytest.approx(19.89, abs=0.05)
    assert _num(hass, "sensor.saros_20_stats_cleaned_area") == pytest.approx(578.9, abs=0.5)
    # Everything the plug measured, from its first reading (10 min before the vacuum's
    # first state: 13 Wh) up to the safety margin 10 min before the end of the data.
    assert _num(hass, "sensor.saros_20_stats_energy") == pytest.approx(3.836, abs=0.002)
    assert 4.5 < _num(hass, "sensor.saros_20_stats_standby_power") < 4.8
    assert hass.states.get("sensor.saros_20_stats_last_cleaning_type").state == "mop"
    assert _num(hass, "sensor.saros_20_stats_last_cleaning_energy") == pytest.approx(179.5, abs=1)
    assert _num(hass, "sensor.saros_20_stats_charging_energy_per_battery_percent") == pytest.approx(1.21, abs=0.02)


async def test_websocket_data(hass: HomeAssistant, setup_entry: Any, hass_ws_client: Any) -> None:
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/entries"})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"][0]["vacuum"] == "vacuum.saros_20"

    await client.send_json({"id": 2, "type": f"{DOMAIN}/data", "vacuum": "vacuum.saros_20"})
    msg = await client.receive_json()
    assert msg["success"]
    data = msg["result"]
    assert data["source"] == "integration"
    assert len(data["sessions"]) == 14
    assert data["days"][0]["date"] == "2027-01-10" and data["days"][-1]["date"] == "2027-01-31"
    assert sum(d["sessions"] for d in data["days"]) == 14
    day29 = next(d for d in data["days"] if d["date"] == "2027-01-17")
    # From the plug's counter; Shelly's own daily statistics show 522 Wh for this day.
    assert day29["energyWh"] == pytest.approx(522, abs=0.5)
    assert data["byType"]["vacuum_then_mop"]["sessions"] == 5
    assert data["entities"]["vacuum"] == "vacuum.saros_20"
    assert data["entities"]["power"] == POWER and data["entities"]["energy"] == ENERGY

    await client.send_json({"id": 3, "type": f"{DOMAIN}/data", "vacuum": "vacuum.other"})
    msg = await client.receive_json()
    assert not msg["success"] and msg["error"]["code"] == "not_found"


async def test_incremental_update_adds_no_duplicates(
    hass: HomeAssistant, setup_entry: Any, reference: dict[str, Any]
) -> None:
    entry, clock = setup_entry
    coord = entry.runtime_data
    energy_before = coord.store_data["totals"]["energy_wh"]["total"]
    # 30 min later: no new data → no new sessions, a little standby energy at most
    clock.t += 1800
    with patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", _fake_fetch(reference)):
        await coord.async_refresh()
    assert len(coord.store_data["sessions"]) == 14
    assert coord.store_data["totals"]["energy_wh"]["total"] - energy_before < 5


async def test_incremental_matches_one_shot(recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]) -> None:
    """Running every 6 hours through the data gives the same sessions as one backfill."""
    await hass.config.async_set_time_zone(reference["time_zone"])
    _set_states(hass, reference)
    start = reference["states"]["sensor.saros_20_status"][0][0]
    end = datetime.fromisoformat(reference["range"]["end"].replace("Z", "+00:00")).timestamp()
    clock = Clock(start + 6 * 3600)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Saros 20",
        unique_id="vacuum.saros_20",
        data={CONF_VACUUM: "vacuum.saros_20", CONF_ENERGY: ENERGY, CONF_POWER: POWER},
    )
    entry.add_to_hass(hass)
    with (
        patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", _fake_fetch(reference)),
        patch(f"{COORD}.time", clock),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coord = entry.runtime_data
        while clock.t < end:
            clock.t = min(end, clock.t + 6 * 3600)
            await coord.async_refresh()
        sessions = coord.store_data["sessions"]
        assert len(sessions) == 14
        golden = json.loads((Path(__file__).parent / "golden" / "saros20_expected.json").read_text("utf-8"))
        for s, ref in zip(sessions, golden["sessions"], strict=True):
            assert s["start"] == pytest.approx(ref["start"], abs=1)
            assert s["type"] == ref["type"]
            assert s["areaM2"] == pytest.approx(ref["areaM2"], abs=0.2)
            assert s["energyWh"]["total"] == pytest.approx(ref["energyWh"]["total"], abs=3)
        total = coord.store_data["totals"]["energy_wh"]["total"]
        assert total == pytest.approx(3836, abs=2)  # same as the one-shot backfill


# --------------------------------------------------------------------- review findings

from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.helpers.update_coordinator import UpdateFailed  # noqa: E402

from custom_components.vacuum_stats.const import ROLE_OPTION  # noqa: E402

from .test_cases import T0, resumed_session  # noqa: E402


def _fetch_from(states: dict[str, list]):
    """Fake recorder: serves `states` (entity id → [(t, state)]) like get_significant_states."""

    async def fetch(self, roles: dict[str, str], start: float, end: float) -> dict[str, list[tuple[float, str]]]:
        out = {}
        for role, eid in roles.items():
            pts = states.get(eid)
            if not pts:
                continue
            before = [p for p in pts if p[0] <= start]
            inside = [(p[0], p[1]) for p in pts if start < p[0] <= end]
            out[role] = ([(start, before[-1][1])] if before else []) + inside
        return out

    return fetch


async def _setup(hass: HomeAssistant, entry: MockConfigEntry, states: dict[str, list], clock: Clock) -> None:
    entry.add_to_hass(hass)
    with (
        patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", _fetch_from(states)),
        patch(f"{COORD}.time", clock),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


def _entry(**data: str) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN, title="Saros 20", unique_id=data.get(CONF_VACUUM, "vacuum.saros_20"), data=data
    )


async def test_b2_five_minute_updates_match_one_run(hass: HomeAssistant, reference: dict[str, Any]) -> None:
    """Rounding must not pile up over many small updates (day energy and standby power)."""
    await hass.config.async_set_time_zone(reference["time_zone"])
    _set_states(hass, reference)
    states = reference["states"]
    t_a = states["sensor.saros_20_status"][0][0] + 3 * 86400
    t_b = t_a + 2 * 86400
    stepped = _entry(**{CONF_VACUUM: "vacuum.saros_20", CONF_ENERGY: ENERGY, CONF_POWER: POWER})
    clock = Clock(t_a)
    await _setup(hass, stepped, states, clock)
    coord = stepped.runtime_data
    with (
        patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", _fetch_from(states)),
        patch(f"{COORD}.time", clock),
    ):
        while clock.t < t_b:
            clock.t += 300
            await coord.async_refresh()

    once = MockConfigEntry(
        domain=DOMAIN,
        title="Once",
        unique_id="once",
        data={CONF_VACUUM: "vacuum.saros_20", CONF_ENERGY: ENERGY, CONF_POWER: POWER},
    )
    await _setup(hass, once, states, Clock(t_b))
    a, b = coord.store_data, once.runtime_data.store_data
    assert a["watermark"] == pytest.approx(b["watermark"])
    for day, d in b["days"].items():
        assert a["days"][day]["energyWh"] == pytest.approx(d["energyWh"], abs=0.5), day
        assert a["days"][day]["standbyH"] == pytest.approx(d["standbyH"], abs=0.01), day
    total_days = sum(d["energyWh"] for d in a["days"].values())
    assert total_days == pytest.approx(a["totals"]["energy_wh"]["total"], abs=0.5)
    assert coord._snapshot()["standby_w"] == pytest.approx(once.runtime_data._snapshot()["standby_w"], abs=0.03)


async def test_b1_resumed_cleaning_is_one_session(hass: HomeAssistant) -> None:
    """A return to the dock and more cleaning 20 min later must not be cut in two."""
    hist = resumed_session()
    states = {
        "vacuum.robot": [(t, "docked") for t, _ in hist["status"][:1]],
        "sensor.robot_status": hist["status"],
        "sensor.robot_battery": hist["battery"],
        "sensor.robot_cleaning_area": hist["area"],
    }
    for eid, pts in states.items():
        attrs = {"device_class": "battery"} if eid.endswith("_battery") else {}
        hass.states.async_set(eid, pts[-1][1], attrs)
    entry = _entry(**{CONF_VACUUM: "vacuum.robot"})
    clock = Clock(T0 + 5 * 60)
    await _setup(hass, entry, states, clock)
    coord = entry.runtime_data
    with (
        patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", _fetch_from(states)),
        patch(f"{COORD}.time", clock),
    ):
        while clock.t < T0 + 400 * 60:
            clock.t += 300
            await coord.async_refresh()
    sessions = coord.store_data["sessions"]
    assert len(sessions) == 1
    assert sessions[0]["durationMin"] == 87
    assert sessions[0]["areaM2"] == 35


async def test_b4_not_ready_while_starting(hass: HomeAssistant, reference: dict[str, Any], hass_ws_client: Any) -> None:
    """An entry that is not loaded yet answers not_ready, not not_found."""
    _set_states(hass, reference)
    entry = _entry(**{CONF_VACUUM: "vacuum.saros_20"})
    entry.add_to_hass(hass)
    with patch(f"{COORD}.VacuumStatsCoordinator._async_update_data", side_effect=UpdateFailed("starting")):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": f"{DOMAIN}/data", "vacuum": "vacuum.saros_20"})
    msg = await client.receive_json()
    assert not msg["success"] and msg["error"]["code"] == "not_ready"


async def test_r5_renamed_vacuum_keeps_working(
    hass: HomeAssistant, reference: dict[str, Any], hass_ws_client: Any
) -> None:
    await hass.config.async_set_time_zone(reference["time_zone"])
    ent_reg = er.async_get(hass)
    reg = ent_reg.async_get_or_create("vacuum", "roborock", "robot-1", suggested_object_id="saros_20")
    assert reg.entity_id == "vacuum.saros_20"
    _set_states(hass, reference)
    entry = _entry(**{CONF_VACUUM: reg.id, CONF_ENERGY: ENERGY, CONF_POWER: POWER})
    end = datetime.fromisoformat(reference["range"]["end"].replace("Z", "+00:00")).timestamp()
    clock = Clock(end)
    await _setup(hass, entry, reference["states"], clock)
    assert entry.runtime_data.vacuum == "vacuum.saros_20"
    sessions_before = len(entry.runtime_data.store_data["sessions"])

    with (
        patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", _fetch_from(reference["states"])),
        patch(f"{COORD}.time", clock),
    ):
        ent_reg.async_update_entity("vacuum.saros_20", new_entity_id="vacuum.robbie")
        await hass.async_block_till_done()
        assert entry.runtime_data.vacuum == "vacuum.robbie"
        assert len(entry.runtime_data.store_data["sessions"]) == sessions_before
        client = await hass_ws_client(hass)
        await client.send_json({"id": 1, "type": f"{DOMAIN}/data", "vacuum": "vacuum.robbie"})
        msg = await client.receive_json()
    assert msg["success"] and len(msg["result"]["sessions"]) == sessions_before


async def test_r6_options_store_only_changes(hass: HomeAssistant, setup_entry: Any) -> None:
    entry, _ = setup_entry
    hass.states.async_set("sensor.other_battery", "50", {"device_class": "battery"})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    user_input = {key: ROLES[role] for role, key in ROLE_OPTION.items()}
    del user_input["status_entity"]  # cleared in the form: switched off
    user_input["battery_entity"] = "sensor.other_battery"  # overridden
    user_input[CONF_ENERGY] = ENERGY
    user_input[CONF_POWER] = POWER
    with patch("custom_components.vacuum_stats.async_setup_entry", return_value=True):
        result = await hass.config_entries.options.async_configure(result["flow_id"], user_input)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        CONF_ENERGY: ENERGY,
        CONF_POWER: POWER,
        "status_entity": "",
        "battery_entity": "sensor.other_battery",
        "timeline_days": 400,
    }


async def test_live_data_shows_the_latest_cleaning(
    hass: HomeAssistant, reference: dict[str, Any], golden: dict[str, Any], hass_ws_client: Any
) -> None:
    """The last mop cleaning is still drying: not stored yet, but the card gets it at once."""
    await hass.config.async_set_time_zone(reference["time_zone"])
    _set_states(hass, reference)
    last = golden["sessions"][-1]
    clock = Clock(last["runEnd"] + 3600)
    entry = _entry(**{CONF_VACUUM: "vacuum.saros_20", CONF_ENERGY: ENERGY, CONF_POWER: POWER})
    await _setup(hass, entry, reference["states"], clock)
    assert len(entry.runtime_data.store_data["sessions"]) == 13
    client = await hass_ws_client(hass)
    with (
        patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", _fetch_from(reference["states"])),
        patch(f"{COORD}.time", clock),
    ):
        await client.send_json({"id": 1, "type": f"{DOMAIN}/data", "vacuum": "vacuum.saros_20"})
        msg = await client.receive_json()
    data = msg["result"]
    assert len(data["sessions"]) == 14
    latest = data["sessions"][-1]
    assert latest["start"] == pytest.approx(last["start"], abs=1)
    assert latest["inProgress"] is True  # the dock is still drying the mop
    assert data["range"]["end"] == pytest.approx(clock.t)


async def test_standby_power_with_energy_counter_only(hass: HomeAssistant, reference: dict[str, Any]) -> None:
    await hass.config.async_set_time_zone(reference["time_zone"])
    _set_states(hass, reference)
    end = datetime.fromisoformat(reference["range"]["end"].replace("Z", "+00:00")).timestamp()
    entry = _entry(**{CONF_VACUUM: "vacuum.saros_20", CONF_ENERGY: ENERGY})
    await _setup(hass, entry, reference["states"], Clock(end))
    assert 4.3 < _num(hass, "sensor.saros_20_stats_standby_power") < 5.3
