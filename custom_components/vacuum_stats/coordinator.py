"""Collects sessions and energy incrementally and keeps them in storage."""

from __future__ import annotations

import asyncio
import copy
from datetime import UTC, date, datetime, timedelta
from functools import partial
import logging
import statistics
import time
from typing import Any

from homeassistant.components.recorder import get_instance, history
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    BACKFILL_DAYS,
    CONF_ENERGY,
    CONF_POWER,
    CONF_TIMELINE_DAYS,
    CONF_VACUUM,
    DEFAULT_TIMELINE_DAYS,
    DOMAIN,
    LOOKBACK_S,
    REFRESH_COOLDOWN_S,
    ROLE_OPTION,
    SAFETY_S,
    STORAGE_VERSION,
    UPDATE_INTERVAL,
)
from .discovery import discover_roles
from .stats import (
    DEFAULTS,
    Computation,
    counter_increase,
    js_round,
    learned,
    local_date,
    local_midnight,
    summarize_by_type,
)

_LOGGER = logging.getLogger(__name__)

type VacuumStatsConfigEntry = ConfigEntry[VacuumStatsCoordinator]

ACTIVITY_KEYS = (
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
# A session is final only after this long without a new cleaning (a return to the dock
# followed by more cleaning within it is the same session).
MERGE_GAP_S = DEFAULTS["merge_gap_s"]
# Bumped when stored timelines must be rebuilt (they are rebuilt from the recorder).
TIMELINE_FORMAT = 2
# Roles whose unit is read from the entity and normalised.
UNIT_ROLES = ("energy", "power", "area", "cleaningTime")


def _empty_data() -> dict[str, Any]:
    return {
        "watermark": None,
        "history_start": None,
        "open_since": None,
        "scale_sums": {"power": 0.0, "counter": 0.0},
        "sessions": [],
        "days": {},
        "totals": {
            "sessions": 0,
            "cleaning_h": 0.0,
            "area_m2": 0.0,
            "energy_wh": dict.fromkeys((*ACTIVITY_KEYS, "total"), 0.0),
            "has_energy": False,
        },
    }


def _window(
    comp: Computation, a: float, b: float, sums: dict[str, float]
) -> tuple[dict[str, float] | None, list[dict[str, Any]]]:
    """Energy and unrounded day buckets for [a, b]; runs in an executor.

    The power→counter scale is a running ratio over all history processed so far
    (``sums`` is updated), so it converges instead of varying window by window.
    """
    scale = None
    if comp.has_power and comp.counter_wh is not None:
        sums["power"] = sums.get("power", 0.0) + comp.power_wh(a, b)
        sums["counter"] = sums.get("counter", 0.0) + comp.covered_counter_wh(a, b)
        if sums["power"] > 0 and sums["counter"] > 0:
            scale = sums["counter"] / sums["power"]
    energy = comp.energy_in(a, b, scale)
    buckets = comp.days([], a, b, rounded=False, scale=scale)
    for i, bk in enumerate(buckets):
        b_end = buckets[i + 1]["start"] if i + 1 < len(buckets) else b
        bk["standbyH"] = comp.standby_hours_in(bk["start"], b_end)
        if comp.counter_wh is not None:
            # Totals follow the plug's own counter exactly; power only splits them by activity.
            bk["energyWh"] = counter_increase(comp.energy, bk["start"], b_end) * 1000
    if energy is not None and comp.counter_wh is not None:
        energy["total"] = counter_increase(comp.energy, a, b) * 1000
    return energy, buckets


def _merge_days(days: dict[str, dict[str, Any]], buckets: list[dict[str, Any]]) -> None:
    """Add unrounded buckets into the stored day map."""
    for bk in buckets:
        d = days.setdefault(
            bk["date"],
            {"start": bk["start"], "energyWh": None, "activityWh": None, "standbyWh": 0.0, "standbyH": 0.0},
        )
        d["start"] = min(d["start"], bk["start"])
        if bk["energyWh"] is not None:
            d["energyWh"] = (d["energyWh"] or 0.0) + bk["energyWh"]
        if bk["activityWh"] is not None:
            acc = d["activityWh"] or dict.fromkeys(ACTIVITY_KEYS, 0.0)
            for k in ACTIVITY_KEYS:
                acc[k] = acc.get(k, 0.0) + bk["activityWh"][k]
            d["activityWh"] = acc
            d["standbyWh"] += bk["activityWh"]["standby"]
            d["standbyH"] += bk["standbyH"]


class VacuumStatsCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Reads recorder history since the last run and adds what is new."""

    config_entry: VacuumStatsConfigEntry

    def __init__(self, hass: HomeAssistant, entry: VacuumStatsConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=UPDATE_INTERVAL,
            request_refresh_debouncer=Debouncer(hass, _LOGGER, cooldown=REFRESH_COOLDOWN_S, immediate=False),
        )
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self.store_data: dict[str, Any] = _empty_data()
        # Day timelines (power and activity) live in their own file: they are large and rarely read.
        self._tl_store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.timeline")
        self.timelines: dict[str, Any] = {"format": TIMELINE_FORMAT, "last_date": None, "days": {}}
        # Updates and a rebuild must not interleave.
        self._lock = asyncio.Lock()

    # ----------------------------------------------------------------- config

    def _resolve(self, value: str | None) -> str | None:
        """Entity id for a stored entity id or entity-registry id (survives renames)."""
        if not value:
            return None
        return er.async_resolve_entity_id(er.async_get(self.hass), value) or value

    @property
    def vacuum(self) -> str:
        return self._resolve(self.config_entry.data[CONF_VACUUM]) or self.config_entry.data[CONF_VACUUM]

    def roles(self) -> dict[str, str]:
        """Role → entity id: discovered, then config/options overrides."""
        entry = self.config_entry
        conf = {**entry.data, **entry.options}
        vacuum = self.vacuum
        roles: dict[str, str] = {"vacuum": vacuum, **discover_roles(self.hass, vacuum)}
        for role, key in ROLE_OPTION.items():
            if key in conf:
                if conf[key]:
                    roles[role] = self._resolve(conf[key]) or conf[key]
                else:
                    roles.pop(role, None)
        for role, key in (("energy", CONF_ENERGY), ("power", CONF_POWER)):
            if resolved := self._resolve(conf.get(key)):
                roles[role] = resolved
        return roles

    def units(self, roles: dict[str, str]) -> dict[str, str | None]:
        """Units of the sensors the computation normalises."""
        out: dict[str, str | None] = {}
        for role in UNIT_ROLES:
            if role in roles and (state := self.hass.states.get(roles[role])):
                out[role] = state.attributes.get("unit_of_measurement")
        return out

    # ---------------------------------------------------------------- storage

    async def async_load(self) -> None:
        stored = await self._store.async_load()
        if stored:
            self.store_data = {**_empty_data(), **stored}
        if (tl := await self._tl_store.async_load()) and tl.get("format") == TIMELINE_FORMAT:
            self.timelines = {**self.timelines, **tl}

    async def async_flush(self) -> None:
        """Write pending changes now (cancels a delayed save)."""
        await self._store.async_save(self.store_data)
        await self._tl_store.async_save(self.timelines)

    async def async_remove_store(self) -> None:
        await self._store.async_remove()
        await self._tl_store.async_remove()

    @property
    def timeline_days(self) -> int:
        return int(self.config_entry.options.get(CONF_TIMELINE_DAYS, DEFAULT_TIMELINE_DAYS))

    @property
    def _tz(self) -> str:
        return str(self.hass.config.time_zone)

    # ---------------------------------------------------------------- history

    async def _async_fetch_history(
        self, roles: dict[str, str], start: float, end: float
    ) -> dict[str, list[tuple[float, str]]]:
        """Recorder history for the role entities as (unix seconds, state) pairs."""
        ids = sorted(set(roles.values()))
        states = await get_instance(self.hass).async_add_executor_job(
            partial(
                history.get_significant_states,
                self.hass,
                datetime.fromtimestamp(start, UTC),
                datetime.fromtimestamp(end, UTC),
                ids,
                include_start_time_state=True,
                significant_changes_only=False,
                minimal_response=False,
                no_attributes=True,
            )
        )
        by_id: dict[str, list[tuple[float, str]]] = {}
        for eid, lst in states.items():
            points: list[tuple[float, str]] = []
            for s in lst:
                # Rows where only attributes changed repeat the same state.
                if points and points[-1][1] == s.state:
                    continue
                points.append((s.last_updated.timestamp(), s.state))
            by_id[eid] = points
        return {role: by_id[eid] for role, eid in roles.items() if eid in by_id}

    def _fetch_start(self, now: float) -> float:
        data = self.store_data
        wm = data["watermark"]
        if wm is None:
            return now - BACKFILL_DAYS * 86400
        start = wm - LOOKBACK_S
        # A long session still open (e.g. paused for hours) must be read from its start.
        if data.get("open_since"):
            start = min(start, data["open_since"] - 3600)
        return start

    async def _async_compute(self, start: float, end: float) -> tuple[Computation, float] | None:
        roles = self.roles()
        hist = await self._async_fetch_history(roles, start, end)
        if not hist.get("vacuum") and not hist.get("status"):
            return None
        first = min(pts[0][0] for pts in hist.values() if pts)
        comp_start = max(start, first)
        comp = await self.hass.async_add_executor_job(
            partial(
                Computation,
                hist,
                time_zone=str(self.hass.config.time_zone),
                start=comp_start,
                end=end,
                units=self.units(roles),
            )
        )
        return comp, comp_start

    # ----------------------------------------------------------------- update

    async def _async_update_data(self) -> dict[str, Any]:
        async with self._lock:
            return await self._async_update_locked()

    async def _async_update_locked(self) -> dict[str, Any]:
        now = time.time()
        data = self.store_data
        backfill = data["watermark"] is None
        computed = await self._async_compute(self._fetch_start(now), now)
        if computed is None:
            _LOGGER.debug("No history yet for %s", self.vacuum)
            return self._snapshot()
        comp, comp_start = computed
        sessions = await self.hass.async_add_executor_job(comp.sessions)
        cutoff = now - SAFETY_S
        from_t = comp_start if backfill else data["watermark"]
        if cutoff <= from_t:
            return self._snapshot()

        self._add_sessions(sessions, cutoff)
        energy, buckets = await self.hass.async_add_executor_job(_window, comp, from_t, cutoff, data["scale_sums"])
        self._add_energy(energy, buckets)
        last_end = data["sessions"][-1]["dockEnd"] if data["sessions"] else -1.0
        pending = [s["start"] for s in sessions if s["start"] > last_end - 60]
        data["open_since"] = min(pending) if pending else None
        if backfill:
            data["history_start"] = comp_start
            _LOGGER.info(
                "Vacuum Stats: backfilled %s sessions for %s from %s",
                len(data["sessions"]),
                self.vacuum,
                datetime.fromtimestamp(comp_start, UTC).isoformat(),
            )
        data["watermark"] = cutoff
        self._store.async_delay_save(lambda: self.store_data, 10)
        try:
            await self._async_store_timelines(comp, comp_start, cutoff)
        except Exception:  # noqa: BLE001 - timelines are extra; statistics must not fail with them
            _LOGGER.warning("Could not store the timeline for %s", self.vacuum, exc_info=True)
        return self._snapshot()

    # --------------------------------------------------------------- timelines

    async def _async_store_timelines(self, comp: Computation, comp_start: float, cutoff: float) -> None:
        """Store the timeline of every local day that ended since the last stored one."""
        tz = self._tz
        tls = self.timelines
        last_complete = date.fromisoformat(local_date(cutoff, tz)) - timedelta(days=1)
        if tls["last_date"]:
            first = date.fromisoformat(tls["last_date"]) + timedelta(days=1)
        else:
            first = date.fromisoformat(local_date(self.store_data["history_start"] or comp_start, tz))
        first = max(first, last_complete - timedelta(days=self.timeline_days - 1))
        if first > last_complete:
            return
        range_start = local_midnight(first.isoformat(), tz)
        range_end = local_midnight((last_complete + timedelta(days=1)).isoformat(), tz)
        if comp_start > max(range_start, self.store_data["history_start"] or 0):
            # The incremental window is too short: read those days (and the hours before) again.
            computed = await self._async_compute(range_start - LOOKBACK_S, range_end)
            if computed is None:
                tls["last_date"] = last_complete.isoformat()
                return
            comp = computed[0]
        day = first
        stored = 0
        while day <= last_complete:
            a = local_midnight(day.isoformat(), tz)
            b = local_midnight((day + timedelta(days=1)).isoformat(), tz)
            tl = await self.hass.async_add_executor_job(comp.timeline, a, b)
            if tl["bands"] or (tl["power"] and any(x is not None for x in tl["power"])):
                tls["days"][day.isoformat()] = tl
                stored += 1
            day += timedelta(days=1)
        tls["last_date"] = last_complete.isoformat()
        self._prune_timelines(last_complete)
        if stored:
            _LOGGER.debug("Stored %s day timelines for %s", stored, self.vacuum)
        self._tl_store.async_delay_save(lambda: self.timelines, 30)

    def _prune_timelines(self, newest: date) -> None:
        oldest = (newest - timedelta(days=self.timeline_days - 1)).isoformat()
        days = self.timelines["days"]
        for k in [k for k in days if k < oldest]:
            del days[k]

    async def async_timeline(self, day: str) -> dict[str, Any] | None:
        """One local day's timeline: stored, or computed from the recorder for days not stored yet."""
        if (tl := self.timelines["days"].get(day)) is not None:
            return tl
        last = self.timelines["last_date"]
        if last and day <= last:
            return None  # before the stored range, or a day without data
        tz = self._tz
        a = local_midnight(day, tz)
        b = local_midnight((date.fromisoformat(day) + timedelta(days=1)).isoformat(), tz)
        now = time.time()
        if a >= now:
            return None
        computed = await self._async_compute(a - LOOKBACK_S, min(b, now))
        if computed is None:
            return None
        tl = await self.hass.async_add_executor_job(computed[0].timeline, a, b)
        has_data = tl["bands"] or (tl["power"] and any(x is not None for x in tl["power"]))
        return tl if has_data else None

    async def async_rebuild(self) -> None:
        """Compute everything again from the history the recorder still has.

        Sessions, days and timelines older than that history are kept as stored; the rest
        (from the first whole day the recorder covers) is replaced by a fresh computation.
        """
        async with self._lock:
            now = time.time()
            computed = await self._async_compute(now - BACKFILL_DAYS * 86400, now)
            if computed is None:
                _LOGGER.warning("Vacuum Stats: no recorder history to rebuild %s from", self.vacuum)
                return
            comp, comp_start = computed
            tz = self._tz
            old = self.store_data
            old_start = old["history_start"]
            keep_old = old_start is not None and old_start < comp_start - 3600
            if keep_old:
                # The recorder's first day may be partial: start from the next midnight.
                cut_day = date.fromisoformat(local_date(comp_start, tz)) + timedelta(days=1)
                cut = local_midnight(cut_day.isoformat(), tz)
            else:
                cut_day = date.fromisoformat(local_date(comp_start, tz))
                cut = comp_start

            new = _empty_data()
            new["history_start"] = old_start if keep_old else comp_start
            if keep_old:
                kept = [s for s in old["sessions"] if s["start"] < cut]
                new["sessions"] = kept
                new["days"] = {k: v for k, v in old["days"].items() if k < cut_day.isoformat()}
                totals = new["totals"]
                totals["sessions"] = len(kept)
                totals["cleaning_h"] = sum(s["durationMin"] for s in kept) / 60
                totals["area_m2"] = sum(s["areaM2"] or 0 for s in kept)
                for d in new["days"].values():
                    if d["energyWh"] is not None:
                        totals["has_energy"] = True
                        totals["energy_wh"]["total"] += d["energyWh"]
                    for k, v in (d["activityWh"] or {}).items():
                        totals["energy_wh"][k] = totals["energy_wh"].get(k, 0.0) + v
            self.store_data = new

            sessions = await self.hass.async_add_executor_job(comp.sessions)
            cutoff = now - SAFETY_S
            self._add_sessions([s for s in sessions if s["start"] >= cut], cutoff)
            energy, buckets = await self.hass.async_add_executor_job(_window, comp, cut, cutoff, new["scale_sums"])
            self._add_energy(energy, buckets)
            last_end = new["sessions"][-1]["dockEnd"] if new["sessions"] else -1.0
            pending = [s["start"] for s in sessions if s["start"] > last_end - 60]
            new["open_since"] = min(pending) if pending else None
            new["watermark"] = cutoff

            tls = self.timelines
            tls["days"] = {k: v for k, v in tls["days"].items() if k < cut_day.isoformat()} if keep_old else {}
            tls["last_date"] = (cut_day - timedelta(days=1)).isoformat() if keep_old else None
            await self._async_store_timelines(comp, comp_start, cutoff)
            await self.async_flush()
            _LOGGER.info(
                "Vacuum Stats: rebuilt %s from %s (%s sessions)", self.vacuum, cut_day.isoformat(), len(new["sessions"])
            )
        self.async_set_updated_data(self._snapshot())

    def _add_sessions(self, sessions: list[dict[str, Any]], cutoff: float) -> None:
        data = self.store_data
        stored = data["sessions"]
        last_end = stored[-1]["dockEnd"] if stored else -1.0
        totals = data["totals"]
        for s in sessions:
            if s["start"] <= last_end - 60:
                continue  # already stored
            # Final only when the dock part is done and no further cleaning can merge into it.
            if s["inProgress"] or s["dockEnd"] > cutoff or s["runEnd"] + MERGE_GAP_S > cutoff:
                break
            stored.append(s)
            last_end = s["dockEnd"]
            totals["sessions"] += 1
            totals["cleaning_h"] += s["durationMin"] / 60
            totals["area_m2"] += s["areaM2"] or 0

    def _add_energy(self, energy: dict[str, float] | None, buckets: list[dict[str, Any]]) -> None:
        totals = self.store_data["totals"]
        if energy is not None:
            totals["has_energy"] = True
            for k, v in energy.items():
                totals["energy_wh"][k] = totals["energy_wh"].get(k, 0.0) + v
        _merge_days(self.store_data["days"], buckets)

    # ---------------------------------------------------------------- outputs

    @staticmethod
    def _standby_w(days: dict[str, dict[str, Any]], sessions: list[dict[str, Any]]) -> float | None:
        """Median standby power of the last 30 complete days."""
        dates = sorted(days)
        recent = dates[-31:-1]
        values = [days[k]["standbyWh"] / days[k]["standbyH"] for k in recent if days[k]["standbyH"] > 0.5]
        if not values:
            # Energy counter only: days without cleaning are all standby.
            starts = [days[k]["start"] for k in dates]
            for i, k in enumerate(dates[:-1]):
                if k not in recent or days[k]["energyWh"] is None:
                    continue
                a, b = starts[i], starts[i + 1]
                if b - a < 20 * 3600 or any(a - 6 * 3600 <= s["start"] < b for s in sessions):
                    continue
                values.append(days[k]["energyWh"] / ((b - a) / 3600))
        return js_round(statistics.median(values), 2) if values else None

    def _snapshot(self) -> dict[str, Any]:
        data = self.store_data
        sessions = data["sessions"]
        return {
            "totals": data["totals"],
            "last_session": sessions[-1] if sessions else None,
            "learned": learned(sessions),
            "standby_w": self._standby_w(data["days"], sessions),
            "watermark": data["watermark"],
        }

    def _build_export(
        self,
        days: dict[str, dict[str, Any]],
        sessions: list[dict[str, Any]],
        energy_wh: dict[str, float],
        has_energy: bool,
        end: float | None,
    ) -> dict[str, Any]:
        dates = sorted(days)
        out_days = []
        for i, k in enumerate(dates):
            d = days[k]
            d_end = days[dates[i + 1]]["start"] if i + 1 < len(dates) else (end or d["start"])
            ds = [s for s in sessions if d["start"] <= s["start"] < d_end]
            out_days.append(
                {
                    "date": k,
                    "start": d["start"],
                    "sessions": len(ds),
                    "cleaningMin": js_round(sum(s["durationMin"] for s in ds), 1),
                    "areaM2": js_round(sum(s["areaM2"] or 0 for s in ds), 1),
                    "energyWh": js_round(d["energyWh"], 1) if d["energyWh"] is not None else None,
                    "activityWh": {a: js_round(v, 1) for a, v in d["activityWh"].items()} if d["activityWh"] else None,
                    "standbyW": js_round(d["standbyWh"] / d["standbyH"], 2) if d["standbyH"] > 0.5 else None,
                }
            )
        finished = [s for s in sessions if not s["inProgress"]]
        lrn = learned(finished)
        return {
            "source": "integration",
            "range": {"start": self.store_data["history_start"], "end": end},
            "today": local_date(time.time(), str(self.hass.config.time_zone)),
            "sessions": sessions,
            "days": out_days,
            "energyWh": {k: js_round(v, 1) for k, v in energy_wh.items()} if has_energy else None,
            "counterWh": None,
            "powerIntegralWh": None,
            "activityHours": {},
            "standbyW": self._standby_w(days, finished),
            "chargeWhPerPct": lrn["chargeWhPerPct"],
            "chargeMinPerPct": lrn["chargeMinPerPct"],
            "byType": summarize_by_type(sessions),
        }

    def export(self) -> dict[str, Any]:
        """Stored sessions and days, in the shape of the card's StatsResult."""
        data = self.store_data
        totals = data["totals"]
        return self._build_export(
            data["days"], data["sessions"], totals["energy_wh"], totals["has_energy"], data["watermark"]
        )

    async def async_export_live(self) -> dict[str, Any]:
        """Stored data plus everything since the watermark, so the latest cleaning shows at once."""
        data = self.store_data
        wm = data["watermark"]
        if wm is None:
            return self.export()
        now = time.time()
        try:
            computed = await self._async_compute(self._fetch_start(now), now)
        except Exception:  # noqa: BLE001 - live part is best effort
            _LOGGER.debug("Live update failed for %s", self.vacuum, exc_info=True)
            computed = None
        if computed is None or now <= wm:
            return self.export()
        comp, _ = computed
        recent = await self.hass.async_add_executor_job(comp.sessions)
        last_end = data["sessions"][-1]["dockEnd"] if data["sessions"] else -1.0
        sessions = data["sessions"] + [s for s in recent if s["start"] > last_end - 60]
        sums = dict(data["scale_sums"])  # a copy: the live part is not stored
        energy, buckets = await self.hass.async_add_executor_job(_window, comp, wm, now, sums)
        days = copy.deepcopy(data["days"])
        _merge_days(days, buckets)
        energy_wh = dict(data["totals"]["energy_wh"])
        has_energy = data["totals"]["has_energy"] or energy is not None
        if energy is not None:
            for k, v in energy.items():
                energy_wh[k] = energy_wh.get(k, 0.0) + v
        return self._build_export(days, sessions, energy_wh, has_energy, now)

    def history_days(self) -> int:
        start = self.store_data["history_start"]
        return 0 if start is None else int((time.time() - start) / 86400)


def ts_to_dt(ts: float | None) -> datetime | None:
    return None if ts is None else datetime.fromtimestamp(ts, UTC)
