"""The Python computation must reproduce the golden results of the TypeScript reference."""

from __future__ import annotations

from datetime import datetime
import importlib.util
import json
import math
from pathlib import Path
import sys
from typing import Any

import pytest

ROOT = Path(__file__).parent
_spec = importlib.util.spec_from_file_location(
    "vacuum_stats_stats", ROOT.parent / "custom_components" / "vacuum_stats" / "stats.py"
)
stats = importlib.util.module_from_spec(_spec)
sys.modules["vacuum_stats_stats"] = stats
_spec.loader.exec_module(stats)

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
    "power": "sensor.dock_plug_power",
    "energy": "sensor.dock_plug_energy",
}


@pytest.fixture(scope="module")
def fixture() -> dict[str, Any]:
    return json.loads((ROOT / "fixtures" / "saros20_sample.json").read_text("utf-8"))


@pytest.fixture(scope="module")
def golden() -> dict[str, Any]:
    return json.loads((ROOT / "golden" / "saros20_expected.json").read_text("utf-8"))


def history(fx: dict[str, Any], roles: dict[str, str] = ROLES) -> dict[str, list[tuple[float, str]]]:
    return {role: [tuple(p) for p in fx["states"][eid]] for role, eid in roles.items() if eid in fx["states"]}


def assert_close(actual: Any, expected: Any, path: str = "$") -> None:
    """Deep equality; floats may differ by one unit in the last rounded digit."""
    if isinstance(expected, dict):
        assert isinstance(actual, dict), path
        assert set(actual) == set(expected), f"{path}: keys {set(actual) ^ set(expected)}"
        for k in expected:
            assert_close(actual[k], expected[k], f"{path}.{k}")
    elif isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected), f"{path}: length"
        for i, (a, e) in enumerate(zip(actual, expected, strict=True)):
            assert_close(a, e, f"{path}[{i}]")
    elif isinstance(expected, bool) or expected is None or isinstance(expected, str):
        assert actual == expected, f"{path}: {actual!r} != {expected!r}"
    else:
        assert isinstance(actual, (int, float)), f"{path}: {actual!r}"
        assert math.isclose(actual, expected, abs_tol=0.011, rel_tol=1e-9) or abs(actual - expected) <= 0.1 + 1e-9, (
            f"{path}: {actual} != {expected}"
        )


def test_matches_golden(fixture: dict[str, Any], golden: dict[str, Any]) -> None:
    result = stats.compute_stats(history(fixture), time_zone=fixture["time_zone"])
    assert_close(json.loads(json.dumps(result)), golden)


def test_reference_figures(fixture: dict[str, Any]) -> None:
    r = stats.compute_stats(history(fixture), time_zone=fixture["time_zone"])
    assert len(r["sessions"]) == 14
    assert r["energyWh"]["total"] == pytest.approx(r["counterWh"], abs=0.5)
    assert 4.5 < r["standbyW"] < 4.7
    s = r["sessions"][1]
    assert s["type"] == "vacuum_then_mop"
    assert [p["areaM2"] for p in s["phases"]] == [33.7, 27.1]


def test_generic_vacuum_with_energy_counter(fixture: dict[str, Any]) -> None:
    roles = {"vacuum": ROLES["vacuum"], "energy": ROLES["energy"]}
    r = stats.compute_stats(history(fixture, roles), time_zone=fixture["time_zone"])
    full = stats.compute_stats(history(fixture), time_zone=fixture["time_zone"])
    assert len(r["sessions"]) == 14
    for s, ref in zip(r["sessions"], full["sessions"], strict=True):
        ref_wh = ref["energyWh"]["total"]
        assert abs(s["energyWh"]["total"] - ref_wh) <= max(4, ref_wh * 0.06)


def test_needs_vacuum_or_status() -> None:
    with pytest.raises(ValueError):
        stats.compute_stats({"power": [(0.0, "5")]})


DAY_START = 1801260000  # 2027-01-30 00:00 Europe/Helsinki


def test_timeline_matches_golden(fixture: dict[str, Any]) -> None:
    golden_tl = json.loads((ROOT / "golden" / "saros20_timeline_day.json").read_text("utf-8"))
    r = stats.compute_stats(
        history(fixture),
        time_zone=fixture["time_zone"],
        timeline={"start": DAY_START, "end": DAY_START + 86400, "step": 300},
    )
    assert_close(json.loads(json.dumps(r["timeline"])), golden_tl)
    assert [p[1] for p in r["timeline"]["peaks"]] == [518, 1278]


def test_timeline_without_power(fixture: dict[str, Any]) -> None:
    roles = {k: v for k, v in ROLES.items() if k not in ("power", "energy")}
    c = stats.Computation(history(fixture, roles), time_zone=fixture["time_zone"])
    tl = c.timeline(DAY_START, DAY_START + 86400)
    assert tl["power"] is None
    assert tl["peaks"] == []
    # Without the power sensor the data ends at the last state change (drying done).
    assert tl["bands"][0][0] == DAY_START
    assert all(a[1] == b[0] for a, b in zip(tl["bands"], tl["bands"][1:], strict=False))
    assert tl["bands"][-1][2] == "drying"


def _h(day: str, h: int, m: int = 0) -> float:
    return datetime.fromisoformat(f"{day}T{h:02d}:{m:02d}:00+02:00").timestamp()


def test_power_cut_reading_is_not_carried_through_the_gap(fixture: dict[str, Any]) -> None:
    """No data 18–21 on 30 Jan (Home Assistant down too) while the dock was drying at ~50 W."""
    a, b = _h("2027-01-30", 18), _h("2027-01-30", 21)
    hist = {k: [p for p in v if p[0] < a or p[0] >= b] for k, v in history(fixture).items()}
    energy = history(fixture)["energy"]
    drop = float(next(p for p in energy if p[0] >= b)[1]) - float(next(p for p in reversed(energy) if p[0] < a)[1])
    hist["energy"] = [(t, str(float(v) - drop)) if t >= b else (t, v) for t, v in hist["energy"]]
    day = _h("2027-01-30", 0)
    r = stats.compute_stats(hist, time_zone=fixture["time_zone"], timeline={"start": day, "end": day + 86400})
    full = stats.compute_stats(history(fixture), time_zone=fixture["time_zone"])
    assert r["energyWh"]["total"] == pytest.approx(r["counterWh"], abs=0.5)
    assert r["standbyW"] == pytest.approx(full["standbyW"], abs=0.05)
    assert r["timeline"]["power"][19 * 12] is None
    assert r["timeline"]["power"][17 * 12] is not None


def test_charging_without_dock_power_is_flagged(fixture: dict[str, Any]) -> None:
    a, b = _h("2027-01-30", 11, 15), _h("2027-01-30", 15)
    hist = history(fixture)
    for role, pts in (("power", [(a, "0")]), ("status", [(a, "charging")])):
        s = hist[role]
        at_b = next(p for p in reversed(s) if p[0] <= b)
        hist[role] = [p for p in s if p[0] < a] + pts + [(b, at_b[1])] + [p for p in s if p[0] > b]
    r = stats.compute_stats(hist, time_zone=fixture["time_zone"])
    flagged = [s for s in r["sessions"] if s["chargeInterrupted"]]
    assert len(flagged) == 1 and _h("2027-01-30", 8) < flagged[0]["start"] < _h("2027-01-30", 10)
