"""The rebuild button: recompute what the recorder has, keep older stored statistics."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest

from .test_integration import COORD, _fetch_from
from .test_timeline import _setup

BUTTON = "button.saros_20_stats_rebuild_statistics"


def _energy(coord: Any) -> float:
    return coord.store_data["totals"]["energy_wh"]["total"]


async def _press(hass: HomeAssistant, fetch: Any, clock: Any) -> None:
    with patch(f"{COORD}.VacuumStatsCoordinator._async_fetch_history", fetch), patch(f"{COORD}.time", clock):
        await hass.services.async_call("button", "press", {"entity_id": BUTTON}, blocking=True)
        await hass.async_block_till_done()


async def test_rebuild_repairs_broken_data(recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]) -> None:
    entry, clock, fetch = await _setup(hass, reference)
    coord = entry.runtime_data
    before = (len(coord.store_data["sessions"]), _energy(coord), sorted(coord.timelines["days"]))
    # Something went wrong: sessions and timelines lost, totals off.
    coord.store_data["sessions"] = coord.store_data["sessions"][:3]
    coord.store_data["totals"]["energy_wh"]["total"] += 500
    coord.timelines["days"] = {}
    assert hass.states.get(BUTTON) is not None
    await _press(hass, fetch, clock)
    assert len(coord.store_data["sessions"]) == before[0] == 14
    assert _energy(coord) == pytest.approx(before[1], abs=0.5)
    assert sorted(coord.timelines["days"]) == before[2]
    assert float(hass.states.get("sensor.saros_20_stats_cleanings").state) == 14


async def test_rebuild_keeps_what_the_recorder_no_longer_has(
    recorder_mock: Any, hass: HomeAssistant, reference: dict[str, Any]
) -> None:
    entry, clock, _ = await _setup(hass, reference)
    coord = entry.runtime_data
    sessions = [dict(s) for s in coord.store_data["sessions"]]
    energy = _energy(coord)
    nov_timeline = coord.timelines["days"]["2027-01-17"]
    # The recorder now keeps history only from 19 Jan 06:00 on.
    purge = 1800331200  # 2027-01-19 06:00 Europe/Helsinki
    recent = {eid: [p for p in pts if p[0] >= purge] for eid, pts in reference["states"].items()}
    await _press(hass, _fetch_from(recent), clock)
    data = coord.store_data
    assert data["history_start"] < purge
    # Sessions before the first whole recorder day are kept as they were; later ones recomputed.
    assert [s["start"] for s in data["sessions"]] == [s["start"] for s in sessions]
    assert [s for s in data["sessions"] if s["start"] < purge] == [s for s in sessions if s["start"] < purge]
    assert _energy(coord) == pytest.approx(energy, abs=3)
    assert data["totals"]["sessions"] == 14
    assert coord.timelines["days"]["2027-01-17"] == nov_timeline
    assert "2027-01-30" in coord.timelines["days"]
