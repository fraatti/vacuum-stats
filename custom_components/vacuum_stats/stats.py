"""Session detection and energy attribution for robot vacuums.

A line-by-line port of the reference implementation in vacuum-stats-card
(``src/stats/compute.ts``). Both are tested against the same golden results
(``tests/golden/saros20_expected.json``); change them together.

Pure Python, no Home Assistant imports: input is recorder history as
``{role: [(unix_seconds, state), ...]}``.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
import math
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

T = TypeVar("T")

ROLES = (
    "vacuum",
    "status",
    "battery",
    "area",
    "cleaningTime",
    "mopAttached",
    "cleaningMode",
    "drying",
    "map",
    "error",
    "power",
    "energy",
)

ACTIVITIES = (
    "standby",
    "charging",
    "charging_drying",
    "drying",
    "mop_washing",
    "bin_emptying",
    "cleaning",
    "other",
    "unknown",
)

# ---------------------------------------------------------------- vocabularies

DOCKED_STATUSES = {"charging", "charging_complete", "charging_problem"}
PREP_STATUSES = {"washing_the_mop", "attaching_the_mop", "detaching_the_mop", "emptying_the_bin"}
INTERRUPTION_STATUSES = {"paused", "charger_disconnected", "error"}
MOP_WASH_STATUS = "washing_the_mop"
BIN_EMPTY_STATUS = "emptying_the_bin"
VACUUM_CLEANING = "cleaning"
VACUUM_DOCKED = "docked"
NO_ERROR_VALUES = {"none", "ok", "no_error", "unknown", "unavailable"}
INVALID = {"unavailable", "unknown", "none", ""}

DEFAULTS = {
    "merge_gap_s": 30 * 60,
    "min_mop_phase_s": 3 * 60,
    "max_dock_part_s": 8 * 3600,
    "standby_threshold_w": 10.0,
    "time_zone": "UTC",
}

PREP_GAP_S = 120
PREP_WINDOW_S = 30 * 60
AREA_TAIL_S = 10 * 60
DOCK_TAIL_S = 5 * 60
MIN_INTERRUPTION_S = 30
# A constant power reading lasting this long is checked against the energy counter (s) ...
STALE_CHECK_S = 20 * 60
# ... and dropped (treated as a gap) when they disagree by more than this (Wh) and half.
STALE_MIN_WH = 10.0
# Dock power below this (W), or no reading, while charging means the dock had no power ...
NO_POWER_W = 1.0
# ... for at least this long (s) in total: charging counts as interrupted.
NO_POWER_S = 5 * 60
# A reading this high (W), and at least PEAK_RATIO times its bin's mean, is kept as a peak.
PEAK_MIN_W = 300.0
PEAK_RATIO = 3.0
TIMELINE_STEP_S = 300
RESET_EPS = 0.5
SETTLE_S = 10 * 60
COUNTER_WINDOW_S = 15 * 60


def is_cleaning_status(s: str | None) -> bool:
    """Roborock statuses that mean the robot is cleaning."""
    if not s:
        return False
    return s in ("cleaning", "manual_mode") or s.endswith("_cleaning")


def js_round(x: float, d: int = 1) -> float:
    """Round half up like JavaScript's Math.round(x * 10**d) / 10**d."""
    f = 10**d
    return math.floor(x * f + 0.5) / f


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    m = len(s) >> 1
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


# --------------------------------------------------------------------- parsing


def is_valid(state: str | None) -> bool:
    return state is not None and state not in INVALID


def parse_number(s: str) -> float | None:
    if not is_valid(s):
        return None
    try:
        n = float(s)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


def parse_string(s: str) -> str | None:
    return s if is_valid(s) else None


def parse_on_off(s: str) -> bool | None:
    return True if s == "on" else False if s == "off" else None


class Timeline[T]:
    """A step-function view of a state series."""

    def __init__(self, points: list[tuple[float, str]] | None, parse: Callable[[str], T | None]) -> None:
        pts = points or []
        self.t: list[float] = [p[0] for p in pts]
        self.v: list[T | None] = [parse(p[1]) for p in pts]

    def __len__(self) -> int:
        return len(self.t)

    @property
    def empty(self) -> bool:
        return not self.t

    def index_at(self, time: float) -> int:
        """Index of the last point at or before ``time``, or -1."""
        return bisect_right(self.t, time) - 1

    def at(self, time: float) -> T | None:
        i = self.index_at(time)
        return None if i < 0 else self.v[i]

    def between(self, a: float, b: float) -> Iterator[tuple[float, T | None]]:
        """Points with a < t <= b."""
        i = self.index_at(a) + 1
        while i < len(self.t) and self.t[i] <= b:
            yield self.t[i], self.v[i]
            i += 1

    def find(self, after: float, pred: Callable[[T | None, float], bool], before: float = math.inf) -> float | None:
        i = self.index_at(after) + 1
        while i < len(self.t) and self.t[i] <= before:
            if pred(self.v[i], self.t[i]):
                return self.t[i]
            i += 1
        return None

    def breakpoints(self, a: float, b: float) -> list[float]:
        return [t for t, _ in self.between(a, b)]


# A drop of more than this fraction is a counter reset; smaller drops are glitches.
RESET_DROP = 0.1


def counter_increase(tl: Timeline[float], a: float, b: float) -> float:
    """Sum of increases of a cumulative counter in (a, b].

    A drop of more than 10 % is a reset (the new value counts from zero); a smaller
    dip is ignored, like Home Assistant's own statistics do.
    """
    prev = tl.at(a)
    total = 0.0
    for _, v in tl.between(a, b):
        if v is None:
            continue
        if prev is None or v >= prev:
            if prev is not None:
                total += v - prev
            prev = v
        elif v < prev * (1 - RESET_DROP):
            total += v
            prev = v
        # else: a small dip – keep the previous reading
    return total


ENERGY_TO_KWH = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0, "GWh": 1e6, "mWh": 1e-6}
POWER_TO_W = {"mW": 0.001, "W": 1.0, "kW": 1000.0, "MW": 1e6}
AREA_TO_M2 = {
    "m²": 1.0,
    "m2": 1.0,
    "cm²": 1e-4,
    "km²": 1e6,
    "ft²": 0.09290304,
    "ft2": 0.09290304,
    "in²": 0.00064516,
    "yd²": 0.83612736,
}
TIME_TO_MIN = {"s": 1 / 60, "min": 1.0, "h": 60.0, "d": 1440.0}


def unit_factor(table: dict[str, float], unit: str | None) -> float:
    """Factor to the computation's units (kWh, W, m², min); unknown units are left as is."""
    return table.get(unit, 1.0) if unit is not None else 1.0


def _scaled(f: float) -> Callable[[str], float | None]:
    def parse(s: str) -> float | None:
        n = parse_number(s)
        return None if n is None else n * f

    return parse


def local_date(time: float, tz: str) -> str:
    return datetime.fromtimestamp(time, ZoneInfo(tz)).strftime("%Y-%m-%d")


def local_midnight(day: str, tz: str) -> float:
    y, m, d = (int(x) for x in day.split("-"))
    return datetime(y, m, d, tzinfo=ZoneInfo(tz)).timestamp()


# ------------------------------------------------------------------ computation


@dataclass
class Slice:
    a: float
    b: float
    activity: str
    w: float | None


def _empty_energy() -> dict[str, float]:
    return dict.fromkeys(ACTIVITIES, 0.0)


def _round_energy(e: dict[str, float]) -> dict[str, float]:
    return {k: js_round(v, 1) for k, v in e.items()}


class Computation:
    """Runs the computation and keeps the slices for further queries."""

    def __init__(self, history: dict[str, list[tuple[float, str]]], **options: Any) -> None:
        self.opt = {**DEFAULTS, **{k: v for k, v in options.items() if v is not None}}
        units = options.get("units") or {}
        h = history
        self.vacuum = Timeline(h.get("vacuum"), parse_string)
        self.status = Timeline(h.get("status"), parse_string)
        self.battery = Timeline(h.get("battery"), parse_number)
        self.area = Timeline(h.get("area"), _scaled(unit_factor(AREA_TO_M2, units.get("area"))))
        self.cleaning_time = Timeline(
            h.get("cleaningTime"), _scaled(unit_factor(TIME_TO_MIN, units.get("cleaningTime")))
        )
        self.mop_attached = Timeline(h.get("mopAttached"), parse_on_off)
        self.cleaning_mode = Timeline(h.get("cleaningMode"), parse_string)
        self.drying = Timeline(h.get("drying"), parse_number)
        self.map = Timeline(h.get("map"), parse_string)
        self.error = Timeline(h.get("error"), parse_string)
        self.power = Timeline(h.get("power"), _scaled(unit_factor(POWER_TO_W, units.get("power"))))
        self.energy = Timeline(h.get("energy"), _scaled(unit_factor(ENERGY_TO_KWH, units.get("energy"))))
        timelines = [
            self.vacuum, self.status, self.battery, self.area, self.cleaning_time, self.mop_attached,
            self.cleaning_mode, self.drying, self.map, self.error, self.power, self.energy,
        ]  # fmt: skip
        if self.status.empty and self.vacuum.empty:
            raise ValueError("needs a vacuum or status history")
        self.driver = self.vacuum if self.status.empty else self.status
        # Some robots never report 100 %: the highest level seen (≥ 90 %) counts as full.
        max_battery = max((v for v in self.battery.v if v is not None), default=-math.inf)
        self.full_level = min(100.0, max_battery) if max_battery >= 90 else 100.0
        all_times = [x for tl in timelines if not tl.empty for x in (tl.t[0], tl.t[-1])]
        self.start: float = options.get("start") or self.driver.t[0]
        self.end: float = options.get("end") or max(all_times)
        self._build_slices()

    # ------------------------------------------------------------- activities

    def classify(self, t: float) -> str:
        drying_on = (self.drying.at(t) or 0) > 0
        battery = self.battery.at(t)

        def dock() -> str:
            if battery is None:
                if drying_on:
                    return "drying"
                w = self.power.at(t)
                return "charging" if w is not None and w > self.opt["standby_threshold_w"] else "standby"
            if drying_on:
                return "charging_drying" if battery < self.full_level else "drying"
            return "charging" if battery < self.full_level else "standby"

        if not self.status.empty:
            s = self.status.at(t)
            if s is None:
                return "unknown"
            if s == MOP_WASH_STATUS:
                return "mop_washing"
            if s == BIN_EMPTY_STATUS:
                return "bin_emptying"
            if s in DOCKED_STATUSES:
                return dock()
            if is_cleaning_status(s):
                return "cleaning"
            return "other"
        v = self.vacuum.at(t)
        if v is None:
            return "unknown"
        if v == VACUUM_DOCKED:
            return dock()
        if v == VACUUM_CLEANING:
            return "cleaning"
        return "other"

    def _build_slices(self) -> None:
        start, end = self.start, self.end
        bps = {start, end}
        for tl in (self.status, self.vacuum, self.battery, self.drying, self.power):
            bps.update(tl.breakpoints(start, end))
        cuts = sorted(x for x in bps if start <= x <= end)
        self.slices: list[Slice] = []
        for a, b in zip(cuts, cuts[1:], strict=False):
            if b <= a:
                continue
            self.slices.append(Slice(a, b, self.classify((a + b) / 2), None if self.power.empty else self.power.at(a)))
        # A reading that stays unchanged across a recorder gap (e.g. a power cut that also stopped
        # Home Assistant) would otherwise count as hours of consumption: when the energy counter
        # disagrees, the slice becomes a gap and its energy comes from the counter.
        if not self.energy.empty:
            for s in self.slices:
                if s.w is None or s.b - s.a < STALE_CHECK_S:
                    continue
                pw = s.w * (s.b - s.a) / 3600
                cw = counter_increase(self.energy, s.a, s.b) * 1000
                if abs(pw - cw) > max(STALE_MIN_WH, 0.5 * max(pw, cw)):
                    s.w = None
        self.activity_hours = dict.fromkeys(ACTIVITIES, 0.0)
        self.power_integral_wh: float | None = None if self.power.empty else 0.0
        for s in self.slices:
            h = (s.b - s.a) / 3600
            self.activity_hours[s.activity] += h
            if s.w is not None and self.power_integral_wh is not None:
                self.power_integral_wh += s.w * h
        self.counter_wh: float | None = None if self.energy.empty else counter_increase(self.energy, start, end) * 1000
        # A power sensor that never reported anything counts as missing.
        self.has_power = self.power_integral_wh is not None and self.power_integral_wh > 0
        # Periods without a power reading: their energy comes from the counter, as "unknown".
        self.gaps: list[list[float]] = []
        if self.has_power and self.counter_wh is not None:
            for s in self.slices:
                if s.w is not None:
                    continue
                if self.gaps and self.gaps[-1][1] == s.a:
                    self.gaps[-1][1] = s.b
                else:
                    self.gaps.append([s.a, s.b])
        covered = self.counter_wh - self.gap_wh(start, end) if self.counter_wh is not None else None
        self.scale = covered / self.power_integral_wh if self.has_power and covered is not None and covered > 0 else 1.0

    def timeline(self, t0: float, t1: float, step: int = TIMELINE_STEP_S) -> dict[str, Any]:
        """Power and activity over [t0, t1) for drawing; same shape as the card's ``TimelineData``."""
        n = max(0, math.ceil((t1 - t0) / step))
        bands: list[list[Any]] = []
        for s in self.slices:
            if s.b <= t0 or s.a >= t1:
                continue
            a, b = max(s.a, t0), min(s.b, t1)
            if bands and bands[-1][2] == s.activity and bands[-1][1] == a:
                bands[-1][1] = b
            else:
                bands.append([a, b, s.activity])
        for band in bands:
            band[0] = js_round(band[0], 0)
            band[1] = js_round(band[1], 0)
        if not self.has_power:
            return {"start": t0, "step": step, "power": None, "bands": bands, "peaks": []}
        wh = [0.0] * n
        cov = [0.0] * n
        for s in self.slices:
            if s.w is None or s.b <= t0 or s.a >= t1:
                continue
            a, b = max(s.a, t0), min(s.b, t1)
            while a < b:
                i = math.floor((a - t0) / step)
                be = min(b, t0 + (i + 1) * step)
                wh[i] = wh[i] + s.w * (be - a)
                cov[i] = cov[i] + (be - a)
                a = be
        mean = [x / c if c >= step / 2 else None for x, c in zip(wh, cov, strict=True)]
        max_w = [-math.inf] * n
        max_t = [0.0] * n
        for t, v in zip(self.power.t, self.power.v, strict=True):
            if t < t0 or t >= t1 or v is None:
                continue
            i = math.floor((t - t0) / step)
            if v > max_w[i]:
                max_w[i] = v
                max_t[i] = t
        peaks = [
            [js_round(max_t[i], 0), js_round(max_w[i], 0)]
            for i, m in enumerate(mean)
            if m is not None and max_w[i] >= PEAK_MIN_W and max_w[i] >= PEAK_RATIO * m
        ]
        return {
            "start": t0,
            "step": step,
            "power": [None if x is None else js_round(x, 1) for x in mean],
            "bands": bands,
            "peaks": peaks,
        }

    def gap_wh(self, a: float, b: float) -> float:
        """Counter energy in [a, b] during periods without a power reading."""
        wh = 0.0
        for g0, g1 in self.gaps:
            if g1 <= a or g0 >= b:
                continue
            wh += counter_increase(self.energy, max(a, g0), min(b, g1)) * 1000
        return wh

    def power_wh(self, a: float, b: float) -> float:
        """Unscaled power integral (Wh) in [a, b], periods with a power reading only."""
        return sum(
            s.w * (min(b, s.b) - max(a, s.a)) / 3600 for s in self.slices if s.w is not None and s.b > a and s.a < b
        )

    def covered_counter_wh(self, a: float, b: float) -> float:
        """Counter increase (Wh) in [a, b] outside the periods without a power reading."""
        if self.counter_wh is None:
            return 0.0
        return counter_increase(self.energy, a, b) * 1000 - self.gap_wh(a, b)

    def energy_in(self, a: float, b: float, scale: float | None = None) -> dict[str, float] | None:
        """Energy (Wh) by activity in [a, b], scaled to the counter; None without data.

        ``scale`` overrides the computation's own power→counter scale (the integration
        keeps a running scale over all history so small windows do not drift).
        """
        k_scale = self.scale if scale is None else scale
        if not self.has_power:
            if self.counter_wh is None:
                return None
            e = _empty_energy()
            e["unknown"] = counter_increase(self.energy, a, b) * 1000
            return {**e, "total": e["unknown"]}
        e = _empty_energy()
        for s in self.slices:
            if s.b <= a or s.a >= b or s.w is None:
                continue
            e[s.activity] += s.w * (min(b, s.b) - max(a, s.a)) / 3600
        total = 0.0
        for k in ACTIVITIES:
            e[k] *= k_scale
            total += e[k]
        extra = self.gap_wh(a, b)
        e["unknown"] += extra
        return {**e, "total": total + extra}

    def standby_hours_in(self, a: float, b: float) -> float:
        return sum(
            (min(b, s.b) - max(a, s.a)) / 3600
            for s in self.slices
            if s.activity == "standby" and s.b > a and s.a < b and s.w is not None
        )

    # --------------------------------------------------------------- sessions

    def _is_clean(self, s: str | None) -> bool:
        return s == VACUUM_CLEANING if self.status.empty else is_cleaning_status(s)

    def _is_docked(self, s: str | None) -> bool:
        return s == VACUUM_DOCKED if self.status.empty else s is not None and s in DOCKED_STATUSES

    def _raw_sessions(self) -> list[dict[str, Any]]:
        raws: list[dict[str, Any]] = []
        dt, dv = self.driver.t, self.driver.v
        cur: dict[str, Any] | None = None
        last_run_end = -math.inf
        for i, t in enumerate(dt):
            if t < self.start or t > self.end:
                continue
            s = dv[i]
            if cur is None and self._is_clean(s):
                st = t
                if not self.status.empty:
                    for j in range(i - 1, -1, -1):
                        tj, sj = dt[j], dv[j]
                        if t - tj > PREP_WINDOW_S or tj <= last_run_end:
                            break
                        dur = dt[j + 1] - tj
                        if sj is not None and sj in PREP_STATUSES:
                            st = tj
                        elif not (self._is_docked(sj) and dur < PREP_GAP_S):
                            break
                cur = {"start": st, "clean_start": t, "run_end": self.end, "in_progress": True}
                continue
            if cur is not None and self._is_docked(s):
                resumes = False
                k = i + 1
                while k < len(dt) and dt[k] - t < self.opt["merge_gap_s"]:
                    if self._is_clean(dv[k]):
                        resumes = True
                        break
                    k += 1
                if resumes:
                    continue
                cur["run_end"] = t
                cur["in_progress"] = False
                raws.append(cur)
                last_run_end = t
                cur = None
        if cur is not None:
            raws.append(cur)
        return raws

    def _settle_time(self, start: float, limit: float) -> float:
        thr = self.opt["standby_threshold_w"]
        if not self.power.empty:
            first = self.power.at(start)
            candidate: float | None = start if (first if first is not None else math.inf) <= thr else None
            for t, v in self.power.between(start, limit):
                if candidate is not None and t - candidate >= SETTLE_S:
                    return candidate
                low = v is not None and v <= thr
                if low and candidate is None:
                    candidate = t
                elif not low:
                    candidate = None
            if candidate is not None and limit - candidate >= SETTLE_S:
                return candidate
            return limit
        if not self.energy.empty:
            t = start
            while t + COUNTER_WINDOW_S <= limit:
                w = counter_increase(self.energy, t, t + COUNTER_WINDOW_S) * 1000 / (COUNTER_WINDOW_S / 3600)
                if w <= thr:
                    return t
                t += COUNTER_WINDOW_S / 3
            return limit
        return min(start + DOCK_TAIL_S, limit)

    def _peaks(self, tl: Timeline[float], run0: float, run1: float) -> tuple[float, list[tuple[float, float]]] | None:
        if tl.empty:
            return None
        at: list[tuple[float, float]] = []
        peak: float | None = None
        peak_t = run0
        prev: float | None = None
        for time, v in tl.between(run0, run1 + AREA_TAIL_S):
            if v is None:
                continue
            if prev is not None and v < prev - RESET_EPS:
                if peak is not None:
                    at.append((peak_t, peak))
                peak = None
            if peak is None or v >= peak:
                peak = v
                peak_t = time
            prev = v
        if peak is not None:
            at.append((peak_t, peak))
        return sum(v for _, v in at), at

    def _time_weighted(self, tl: Timeline[str], a: float, b: float) -> dict[str, float]:
        pts = [(a, tl.at(a)), *tl.between(a, b)]
        out: dict[str, float] = {}
        for k, (t0, v) in enumerate(pts):
            if v is None:
                continue
            t1 = pts[k + 1][0] if k + 1 < len(pts) else b
            out[v] = out.get(v, 0.0) + (t1 - t0)
        return out

    def sessions(self) -> list[dict[str, Any]]:
        raws = self._raw_sessions()
        out: list[dict[str, Any]] = []
        for idx, r in enumerate(raws):
            next_start = raws[idx + 1]["start"] if idx + 1 < len(raws) else self.end
            run0, run1 = r["clean_start"], r["run_end"]

            battery_start = self.battery.at(run0)
            battery_end = self.battery.at(run1)
            battery_used: float | None = None if self.battery.empty else 0.0
            if battery_used is not None:
                prev = battery_start
                for _, v in self.battery.between(run0, run1):
                    if v is None:
                        continue
                    if prev is not None and v < prev:
                        battery_used += prev - v
                    prev = v
            t_full: float | None = None
            if not self.battery.empty:
                t_full = (
                    run1
                    if (battery_end or 0) >= self.full_level
                    else self.battery.find(
                        run1,
                        lambda v, _t: v is not None and v >= self.full_level,
                        min(next_start, run1 + self.opt["max_dock_part_s"]),
                    )
                )

            dry_on: float | None = None
            dry_off: float | None = None
            if not self.drying.empty and not r["in_progress"]:
                on_at = run1 - 120 if (self.drying.at(run1 - 120) or 0) > 0 else None
                dry_on = (
                    on_at
                    if on_at is not None
                    else self.drying.find(run1 - 120, lambda v, _t: v is not None and v > 0, run1 + 1800)
                )
                if dry_on is not None:
                    dry_off = self.drying.find(
                        dry_on, lambda v, _t: v == 0, min(next_start, run1 + self.opt["max_dock_part_s"])
                    )

            dock_limit = min(next_start, run1 + self.opt["max_dock_part_s"], self.end)
            # The data ends before the dock has finished (still charging or drying): not done yet.
            open_at_end = dock_limit == self.end
            in_progress = r["in_progress"]
            if in_progress:
                dock_end = self.end
            elif self.battery.empty and self.drying.empty:
                dock_end = self._settle_time(run1, dock_limit)
                if open_at_end and dock_end >= self.end and not (self.power.empty and self.energy.empty):
                    in_progress = True
            else:
                charging = not self.battery.empty and t_full is None
                drying = dry_on is not None and dry_off is None
                if open_at_end and (charging or drying):
                    in_progress = True
                    dock_end = self.end
                else:
                    ends = [run1, t_full if t_full is not None else run1, dry_off if dry_off is not None else run1]
                    dock_end = min(max(ends) + DOCK_TAIL_S, dock_limit)

            mop_intervals: list[tuple[float, float]] = []
            if not self.mop_attached.empty:
                on_since: float | None = run0 if self.mop_attached.at(run0) else None
                for t, v in self.mop_attached.between(run0, run1):
                    if v and on_since is None:
                        on_since = t
                    elif not v and on_since is not None:
                        mop_intervals.append((on_since, t))
                        on_since = None
                if on_since is not None:
                    mop_intervals.append((on_since, run1))
            mops = [(a, b) for a, b in mop_intervals if b - a >= self.opt["min_mop_phase_s"]]
            phases: list[dict[str, Any]] = []
            cursor = run0
            for a, b in mops:
                if a - cursor >= 60:
                    phases.append({"type": "vacuum", "start": cursor, "end": a, "areaM2": None})
                phases.append({"type": "mop", "start": a, "end": b, "areaM2": None})
                cursor = b
            if run1 - cursor >= 60 and (phases or not self.mop_attached.empty):
                phases.append({"type": "vacuum", "start": cursor, "end": run1, "areaM2": None})

            mop_washes = 0
            bin_emptyings = 0
            interruptions = 0
            int_start: float | None = None
            prev_status = self.status.at(r["start"] - 1)
            for t, s in self.status.between(r["start"] - 1, dock_end):
                # Count transitions, not repeated reports of the same state.
                if s == MOP_WASH_STATUS and prev_status != MOP_WASH_STATUS:
                    mop_washes += 1
                elif s == BIN_EMPTY_STATUS and prev_status != BIN_EMPTY_STATUS:
                    bin_emptyings += 1
                prev_status = s
                is_int = s is not None and s in INTERRUPTION_STATUSES and run0 < t < run1
                if is_int and int_start is None:
                    int_start = t
                elif not is_int and int_start is not None:
                    if t - int_start >= MIN_INTERRUPTION_S:
                        interruptions += 1
                    int_start = None
            if int_start is not None and run1 - int_start >= MIN_INTERRUPTION_S:
                interruptions += 1

            errors: list[str] = []
            e0 = self.error.at(run0)
            if e0 and e0 not in NO_ERROR_VALUES:
                errors.append(e0)
            for _, v in self.error.between(run0, run1):
                if v and v not in NO_ERROR_VALUES and v not in errors:
                    errors.append(v)

            run_len = max(1.0, run1 - run0)
            mop_len = sum(b - a for a, b in mops)
            if not self.mop_attached.empty:
                if not mops:
                    stype = "vacuum"
                elif mop_len / run_len >= 0.9:
                    mop_t = both_t = 0.0
                    for a, b in mops:
                        w = self._time_weighted(self.cleaning_mode, a, b)
                        mop_t += w.get("mop", 0.0)
                        both_t += w.get("vac_and_mop", 0.0)
                    # Without a cleaning-mode select (most Roborocks mop while vacuuming) the
                    # mop-only case cannot be told apart, so the common case wins.
                    stype = "mop" if mop_t > both_t else "vacuum_and_mop"
                else:
                    stype = "vacuum_then_mop"
            elif not self.status.empty:
                stype = "mop" if mop_washes > 0 or dry_on is not None else "vacuum"
            else:
                stype = "unknown"

            area = self._peaks(self.area, run0, run1)
            ctime = self._peaks(self.cleaning_time, run0, run1)
            if area and phases:
                for t, v in area[1]:
                    ph = next((p for p in phases if p["start"] <= t <= p["end"] + AREA_TAIL_S), phases[-1])
                    ph["areaM2"] = js_round((ph["areaM2"] or 0) + v, 1)

            map_value: str | None = None
            if not self.map.empty:
                dur = self._time_weighted(self.map, run0, run1)
                if dur:
                    map_value = max(dur.items(), key=lambda kv: kv[1])[0]

            # Charging interrupted: a charging problem, or the dock without power while it should charge.
            charge_to = t_full if t_full is not None else dock_end
            charge_interrupted = _time_where(self.status, run1, charge_to, lambda v: v == "charging_problem") > 0
            if not charge_interrupted and not self.power.empty:
                low = _time_where(self.power, run1, charge_to, lambda v: v is None or v < NO_POWER_W)
                charge_interrupted = low >= NO_POWER_S

            energy = self.energy_in(r["start"], dock_end)
            out.append(
                {
                    "id": datetime.fromtimestamp(r["start"], UTC)
                    .isoformat(timespec="milliseconds")
                    .replace("+00:00", "Z"),
                    "start": r["start"],
                    "runEnd": run1,
                    "dockEnd": dock_end,
                    "inProgress": in_progress,
                    "type": stype,
                    "map": map_value,
                    "durationMin": js_round((run1 - run0) / 60, 1),
                    "robotCleaningTimeMin": js_round(ctime[0], 1) if ctime else None,
                    "areaM2": js_round(area[0], 1) if area else None,
                    "phases": phases,
                    "batteryStart": battery_start,
                    "batteryEnd": battery_end,
                    "batteryUsedPct": battery_used,
                    "chargeMinutes": js_round((t_full - run1) / 60, 0) if t_full is not None else None,
                    "chargeInterrupted": charge_interrupted,
                    "mopWashes": mop_washes,
                    "binEmptyings": bin_emptyings,
                    "interruptions": interruptions,
                    "errors": errors,
                    "dryingMinutes": js_round((dry_off - dry_on) / 60, 0)
                    if dry_on is not None and dry_off is not None
                    else None,
                    "energyWh": _round_energy(energy) if energy else None,
                }
            )
        return out

    # --------------------------------------------------------------------- days

    def days(
        self,
        sessions: list[dict[str, Any]],
        start: float | None = None,
        end: float | None = None,
        rounded: bool = True,
        scale: float | None = None,
    ) -> list[dict[str, Any]]:
        """Local-day buckets in [start, end] (defaults to the whole range).

        ``rounded=False`` keeps full precision, for adding buckets up over many updates.
        """
        rnd = js_round if rounded else (lambda x, _d=1: x)
        k_scale = self.scale if scale is None else scale
        tz = self.opt["time_zone"]
        a = self.start if start is None else start
        stop = self.end if end is None else end
        has_power = self.has_power
        out: list[dict[str, Any]] = []
        day = local_date(a, tz)
        while a < stop:
            nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
            b = min(stop, local_midnight(nxt, tz))
            wh = standby_wh = standby_h = 0.0
            act = _empty_energy()
            for s in self.slices:
                if s.b <= a or s.a >= b or s.w is None:
                    continue
                h = (min(b, s.b) - max(a, s.a)) / 3600
                wh += s.w * h * k_scale
                act[s.activity] += s.w * h * k_scale
                if s.activity == "standby":
                    standby_wh += s.w * h * k_scale
                    standby_h += h
            if has_power:
                extra = self.gap_wh(a, b)
                wh += extra
                act["unknown"] += extra
            counter = None if has_power or self.counter_wh is None else counter_increase(self.energy, a, b) * 1000
            day_sessions = [s for s in sessions if a <= s["start"] < b]
            out.append(
                {
                    "date": day,
                    "start": a,
                    "sessions": len(day_sessions),
                    "cleaningMin": rnd(sum(s["durationMin"] for s in day_sessions), 1),
                    "areaM2": rnd(sum(s["areaM2"] or 0 for s in day_sessions), 1),
                    "energyWh": rnd(wh, 1) if has_power else rnd(counter, 1) if counter is not None else None,
                    "activityWh": {k: rnd(act[k], 1) for k in ACTIVITIES} if has_power else None,
                    "standbyW": rnd(standby_wh / standby_h, 2) if standby_h > 0.5 else None,
                }
            )
            a = b
            day = nxt
        return out


def summarize_by_type(sessions: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per-type totals and efficiency figures (in-progress sessions skipped)."""
    by_type: dict[str, dict[str, Any]] = {}
    used: dict[str, float] = {}
    for s in sessions:
        if s["inProgress"]:
            continue
        g = by_type.setdefault(
            s["type"],
            {
                "sessions": 0,
                "cleaningMin": 0.0,
                "areaM2": 0.0,
                "energyWh": 0.0 if s["energyWh"] else None,
                "speedM2PerH": None,
                "whPerM2": None,
                "whPerSession": None,
                "batteryPctPerM2": None,
            },
        )
        g["sessions"] += 1
        g["cleaningMin"] += s["durationMin"]
        g["areaM2"] += s["areaM2"] or 0
        if g["energyWh"] is not None and s["energyWh"]:
            g["energyWh"] += s["energyWh"]["total"]
        used[s["type"]] = used.get(s["type"], 0.0) + (s["batteryUsedPct"] or 0)
    for stype, g in by_type.items():
        u = used.get(stype, 0.0)
        g["cleaningMin"] = js_round(g["cleaningMin"], 1)
        g["areaM2"] = js_round(g["areaM2"], 1)
        g["speedM2PerH"] = (
            js_round(g["areaM2"] / (g["cleaningMin"] / 60), 1) if g["cleaningMin"] > 0 and g["areaM2"] > 0 else None
        )
        g["whPerM2"] = (
            js_round(g["energyWh"] / g["areaM2"], 2) if g["energyWh"] is not None and g["areaM2"] > 0 else None
        )
        g["whPerSession"] = js_round(g["energyWh"] / g["sessions"], 1) if g["energyWh"] is not None else None
        g["batteryPctPerM2"] = js_round(u / g["areaM2"], 2) if g["areaM2"] > 0 and u > 0 else None
        if g["energyWh"] is not None:
            g["energyWh"] = js_round(g["energyWh"], 1)
    return by_type


def _time_where(tl: Timeline[Any], a: float, b: float, pred: Callable[[Any], bool]) -> float:
    """Seconds in [a, b] during which the timeline's value satisfies ``pred`` (no reading = None)."""
    if tl.empty or b <= a:
        return 0.0
    total = 0.0
    cur = tl.at(a)
    ct = a
    for pt, pv in tl.between(a, b):
        if pred(cur):
            total += pt - ct
        cur, ct = pv, pt
    if pred(cur):
        total += b - ct
    return total


def learned(sessions: list[dict[str, Any]]) -> dict[str, float | None]:
    """Charging energy and time per battery percent, learned from finished sessions."""
    wh = _median(
        [
            (s["energyWh"]["total"] - s["energyWh"]["bin_emptying"] - s["energyWh"]["mop_washing"])
            / s["batteryUsedPct"]
            for s in sessions
            if not s["dryingMinutes"]
            and (s["batteryUsedPct"] or 0) >= 10
            and s["energyWh"]
            and not s.get("chargeInterrupted")
        ]
    )
    mins = _median(
        [
            s["chargeMinutes"] / s["batteryUsedPct"]
            for s in sessions
            if (s["batteryUsedPct"] or 0) >= 10 and s["chargeMinutes"] is not None and not s.get("chargeInterrupted")
        ]
    )
    return {
        "chargeWhPerPct": js_round(wh, 2) if wh is not None else None,
        "chargeMinPerPct": js_round(mins, 2) if mins is not None else None,
    }


def compute_stats(history: dict[str, list[tuple[float, str]]], **options: Any) -> dict[str, Any]:
    """The full result, same shape as the TypeScript ``computeStats``."""
    c = Computation(history, **options)
    sessions = c.sessions()
    total = c.energy_in(c.start, c.end)
    standby_w: float | None = None
    if c.has_power:
        h = c.activity_hours["standby"]
        standby_w = total["standby"] / h if h > 0 and total else None
    elif c.counter_wh is not None:
        in_sessions = sum((s["energyWh"] or {}).get("total", 0) for s in sessions)
        hours_in = sum((s["dockEnd"] - s["start"]) / 3600 for s in sessions)
        hours_out = (c.end - c.start) / 3600 - hours_in
        standby_w = (c.counter_wh - in_sessions) / hours_out if hours_out > 1 else None
    lrn = learned(sessions)
    out: dict[str, Any] = {
        "range": {"start": c.start, "end": c.end},
        "sessions": sessions,
        "energyWh": _round_energy(total) if total else None,
        "counterWh": js_round(c.counter_wh, 1) if c.counter_wh is not None else None,
        "powerIntegralWh": js_round(c.power_integral_wh, 1) if c.power_integral_wh is not None else None,
        "activityHours": {k: js_round(v, 2) for k, v in c.activity_hours.items()},
        "standbyW": js_round(standby_w, 2) if standby_w is not None else None,
        "chargeWhPerPct": lrn["chargeWhPerPct"],
        "chargeMinPerPct": lrn["chargeMinPerPct"],
        "byType": summarize_by_type(sessions),
        "days": c.days(sessions),
    }
    if tl := options.get("timeline"):
        out["timeline"] = c.timeline(
            tl.get("start") or c.start, tl.get("end") or c.end, tl.get("step") or TIMELINE_STEP_S
        )
    return out
