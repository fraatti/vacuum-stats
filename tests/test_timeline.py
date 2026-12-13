"""Day timelines: stored by the integration, served to the card over the websocket."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.storage import Store
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vacuum_stats.const import CONF_ENERGY, CONF_POWER, CONF_TIMELINE_DAYS, CONF_VACUUM, DOMAIN

from .test_integration import COORD, ENERGY, POWER, Clock, _fetch_from, _set_states
from .test_stats import assert_close

GOLDEN = Path(__file__).parent / "golden" / "saros20_timeline_day.json"


async def _setup(
    hass: HomeAssistant, reference: dict[str, Any], options: dict[str, Any] | None = None, entry_id: str | None = None
):
    await hass.config.async_set_time_zone(reference["time_zone"])
    _set_states(hass, reference)
    end = datetime.fromisoformat(reference["range"]["end"].replace("Z", "+00:00")).timestamp()
    clock = Clock(end)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Saros 20",
        unique_id="vacuum.saros_20",
        data={CONF_VACUUM: "vacuum.saros_20", CONF_ENERGY: ENERGY, CONF_POWER: POWER},
        options=options or {},
        **({"entry_id": entry_id} if entry_id else {}),
    )
    entry.add_to_hass(hass)
    fetch = _fetch_from(reference["states"])
    with patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", fetch), patch(f"{COORD}.time", clock):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry, clock, fetch


async def test_backfill_stores_every_complete_day(
    recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]
) -> None:
    entry, _, _ = await _setup(hass, reference)
    tls = entry.runtime_data.timelines
    assert tls["last_date"] == "2027-01-30"
    assert sorted(tls["days"]) == [f"2027-01-{d}" for d in range(10, 31)]
    day = tls["days"]["2027-01-30"]
    assert_close(json.loads(json.dumps(day)), json.loads(GOLDEN.read_text("utf-8")))


def _req(i: int, day: str) -> dict[str, Any]:
    return {"id": i, "type": f"{DOMAIN}/timeline", "vacuum": "vacuum.saros_20", "date": day}


async def test_websocket_timeline(
    recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any], hass_ws_client: Any
) -> None:
    entry, clock, fetch = await _setup(hass, reference)
    client = await hass_ws_client(hass)
    with patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", fetch), patch(f"{COORD}.time", clock):
        await client.send_json(
            {"id": 1, "type": f"{DOMAIN}/timeline", "vacuum": "vacuum.saros_20", "date": "2027-01-30"}
        )
        stored = (await client.receive_json())["result"]
        # Today is not stored yet: computed from the recorder on request.
        await client.send_json(
            {"id": 2, "type": f"{DOMAIN}/timeline", "vacuum": "vacuum.saros_20", "date": "2027-01-31"}
        )
        today = (await client.receive_json())["result"]
        await client.send_json(
            {"id": 3, "type": f"{DOMAIN}/timeline", "vacuum": "vacuum.saros_20", "date": "2026-10-01"}
        )
        before = await client.receive_json()
        await client.send_json(
            {"id": 4, "type": f"{DOMAIN}/timeline", "vacuum": "vacuum.saros_20", "date": "13.12.2026"}
        )
        bad = await client.receive_json()
    assert [p[1] for p in stored["peaks"]] == [518, 1278]
    assert len(stored["power"]) == 288
    assert today["bands"] and today["bands"][0][0] == entry.runtime_data.timelines["days"]["2027-01-30"]["bands"][-1][1]
    assert before["success"] and before["result"] is None
    assert not bad["success"]


async def test_retention_option_keeps_the_newest_days(
    recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]
) -> None:
    entry, _, _ = await _setup(hass, reference, {CONF_TIMELINE_DAYS: 7})
    assert sorted(entry.runtime_data.timelines["days"]) == [f"2027-01-{d}" for d in range(24, 31)]


async def test_next_day_is_added_and_saved(recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]) -> None:
    entry, clock, fetch = await _setup(hass, reference)
    coord = entry.runtime_data
    clock.t += 86400
    with patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", fetch), patch(f"{COORD}.time", clock):
        await coord.async_refresh()
        await coord.async_flush()
    assert coord.timelines["last_date"] == "2027-01-31"
    assert "2027-01-31" in coord.timelines["days"]
    saved = await coord._tl_store.async_load()
    assert saved["last_date"] == "2027-01-31"


async def test_removed_entry_deletes_everything(
    recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]
) -> None:
    entry, _, _ = await _setup(hass, reference)
    coord = entry.runtime_data
    await coord.async_flush()
    assert await coord._tl_store.async_load()
    assert await coord._store.async_load()
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    assert er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    # Both stored files, the device and every entity (sensors and the rebuild button) are gone.
    assert await coord._tl_store.async_load() is None
    assert await coord._store.async_load() is None
    assert not er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    assert not dr.async_entries_for_config_entry(dev_reg, entry.entry_id)


async def test_old_timeline_format_is_rebuilt(
    recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]
) -> None:
    """Timelines saved before the format number (or with an older one) are rebuilt from the recorder."""
    old = Store(hass, 1, f"{DOMAIN}.old_entry.timeline")
    await old.async_save({"last_date": "2027-01-30", "days": {"2027-01-30": {"bands": []}}})
    entry, _, _ = await _setup(hass, reference, entry_id="old_entry")
    assert entry.runtime_data.timelines["format"] == 2
    assert len(entry.runtime_data.timelines["days"]) == 21
