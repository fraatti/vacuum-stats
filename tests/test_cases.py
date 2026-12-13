"""Synthetic cases for the review findings; the same cases and numbers as the card's test/fixes.test.ts."""

from __future__ import annotations

import pytest

from .test_stats import stats

T0 = 1_800_000_000


def at(*pts: tuple[float, str]) -> list[tuple[float, str]]:
    return [(T0 + m * 60, s) for m, s in pts]


def basic_session(full_at: int = 100, top: str = "100") -> dict[str, list[tuple[float, str]]]:
    return {
        "status": at(
            (0, "charging"), (10, "segment_cleaning"), (48, "returning_home"), (50, "charging"), (300, "charging")
        ),
        "battery": at((0, top), (10, top), (30, "80"), (50, "70"), (75, "85"), (full_at, top), (300, top)),
        "power": at((0, "4"), (10, "0"), (50, "30"), (full_at, "4"), (300, "4")),
        "energy": at((0, "1.000"), (10, "1.0007"), (50, "1.0007"), (full_at, "1.0257"), (300, "1.0390")),
    }


def resumed_session() -> dict[str, list[tuple[float, str]]]:
    return {
        "status": at(
            (0, "charging"),
            (10, "segment_cleaning"),
            (38, "returning_home"),
            (40, "charging"),
            (60, "segment_cleaning"),
            (95, "returning_home"),
            (97, "charging"),
            (400, "charging"),
        ),
        "battery": at((0, "100"), (40, "60"), (60, "75"), (97, "50"), (160, "100"), (400, "100")),
        "area": at((0, "5"), (11, "0"), (39, "20"), (61, "21"), (96, "35")),
    }


def counter(*values: str) -> float:
    tl = stats.Timeline(at(*[(i, v) for i, v in enumerate(values)]), stats.parse_number)
    return stats.counter_increase(tl, T0 - 1, T0 + 1e6)


def test_counter_dip_is_a_glitch() -> None:
    assert counter("12.345", "12.344", "12.350") == pytest.approx(0.005, abs=1e-6)


def test_counter_big_drop_is_a_reset() -> None:
    assert counter("100", "101", "0.5", "2") == pytest.approx(3, abs=1e-6)


def test_battery_topping_at_99_counts_as_full() -> None:
    r = stats.compute_stats(basic_session(100, "99"))
    s = r["sessions"][0]
    assert not s["inProgress"]
    assert s["chargeMinutes"] == 50
    assert s["dockEnd"] == T0 + 105 * 60
    assert s["energyWh"]["total"] > 20
    assert r["standbyW"] == pytest.approx(4, abs=0.5)
    ref = stats.compute_stats(basic_session(100, "100"))["sessions"][0]
    assert s["energyWh"]["total"] == pytest.approx(ref["energyWh"]["total"], abs=0.05)


def test_power_gap_uses_the_counter() -> None:
    h = basic_session()
    h["power"] = at((0, "4"), (10, "0"), (50, "unavailable"), (100, "4"), (300, "4"))
    r = stats.compute_stats(h)
    assert r["energyWh"]["total"] == pytest.approx(r["counterWh"], abs=0.1)
    assert r["energyWh"]["unknown"] == pytest.approx(25, abs=0.5)
    assert r["sessions"][0]["energyWh"]["unknown"] == pytest.approx(25, abs=0.5)


def test_power_that_never_reported_is_ignored() -> None:
    h = basic_session()
    h["power"] = at((0, "unavailable"))
    assert stats.compute_stats(h)["energyWh"]["total"] == pytest.approx(39, abs=0.5)


def test_units_energy_wh_and_power_kw() -> None:
    ref = stats.compute_stats(basic_session())
    h = basic_session()
    h["energy"] = [(t, str(float(v) * 1000)) for t, v in h["energy"]]
    h["power"] = [(t, str(float(v) / 1000)) for t, v in h["power"]]
    r = stats.compute_stats(h, units={"energy": "Wh", "power": "kW"})
    assert r["energyWh"]["total"] == pytest.approx(ref["energyWh"]["total"], abs=1e-6)
    assert r["standbyW"] == pytest.approx(ref["standbyW"], abs=1e-6)


def test_units_area_ft2_and_time_seconds() -> None:
    r = stats.compute_stats(
        {
            "status": at((0, "charging"), (10, "cleaning"), (40, "charging"), (200, "charging")),
            "area": at((0, "0"), (39, "107.64")),
            "cleaningTime": at((0, "0"), (39, "1800")),
        },
        units={"area": "ft²", "cleaningTime": "s"},
    )
    assert r["sessions"][0]["areaM2"] == pytest.approx(10, abs=0.05)
    assert r["sessions"][0]["robotCleaningTimeMin"] == 30


def test_repeated_status_counts_once() -> None:
    r = stats.compute_stats(
        {
            "status": at(
                (0, "charging"),
                (10, "washing_the_mop"),
                (11, "washing_the_mop"),
                (13, "segment_cleaning"),
                (40, "charging"),
                (200, "charging"),
            )
        }
    )
    assert r["sessions"][0]["mopWashes"] == 1


def test_resumed_session_is_one_session() -> None:
    r = stats.compute_stats(resumed_session())
    assert len(r["sessions"]) == 1
    assert r["sessions"][0]["durationMin"] == 87
    assert r["sessions"][0]["areaM2"] == 35
