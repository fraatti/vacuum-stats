# Vacuum Stats – specification (v0.1 draft)

Status: draft for review · Date: 2027-01-31 · License: MIT

Vacuum Stats collects usage and energy statistics for a robot vacuum in Home
Assistant: how often and how long it cleans, how much area, and – if an energy
or power sensor is available – how much electricity each cleaning and each dock
activity uses.

Primary target: **Roborock** (core `roborock` integration). Other brands work
with reduced detail: anything that exposes a standard `vacuum` entity gets
session counts and times.

---

## 1. Components

| Repo | HACS category | Purpose |
|---|---|---|
| `vacuum-stats` | Integration | Runs in the background, detects cleaning sessions as they happen, stores them permanently and exposes sensors with long-term statistics. |
| `vacuum-stats-card` | Dashboard (plugin) | Lovelace card that shows the statistics. |

The card prefers data from the integration. Without the integration it falls
back to computing sessions from the recorder history (limited to
`purge_keep_days`).

Both are generic, both are translated (English and Finnish from v0.1). All code,
file names, entity ids and config keys are in English.

### Non-goals (v0.1)

- Controlling the vacuum (start/stop/rooms) – use an existing vacuum card.
- Map rendering.
- Per-room statistics, electricity cost, usage heatmap, consumables
  (planned later, see §12).

---

## 2. Terminology

| Term | Meaning |
|---|---|
| **Session** | One cleaning job from leaving the dock until the robot is back and the dock has finished its post-clean work (charging to full, mop drying). |
| **Run part** | Session time with the robot away from the dock (cleaning, returning, mid-job mop washes). |
| **Dock part** | From the final return to the dock until the battery is full and drying has finished, or the next session starts. |
| **Phase** | Part of the run with one cleaning type: `vacuum` or `mop`. |
| **Standby** | Docked, battery full, no dock activity. |

---

## 3. Inputs

Configured in the integration's config flow (and in the card editor for the
fallback mode). Only the vacuum is required; the rest are discovered from the
vacuum's device and can be changed.

| Key | Example (Saros 20) | Required | Used for |
|---|---|---|---|
| `vacuum` | `vacuum.saros_20` | yes | session start/end (generic states) |
| `energy_entity` | `sensor.dock_plug_energy` | no | energy totals (energy counter) |
| `power_entity` | `sensor.dock_plug_power` | no | energy split by activity, standby power |
| `status_sensor` | `sensor.saros_20_status` | no | detailed states (washing_the_mop, emptying_the_bin, …) |
| `battery_sensor` | `sensor.saros_20_battery` | no | battery used, charge time |
| `area_sensor` | `sensor.saros_20_cleaning_area` | no | area per session |
| `cleaning_time_sensor` | `sensor.saros_20_cleaning_time` | no | robot-reported cleaning time |
| `mop_attached_sensor` | `binary_sensor.saros_20_mop_attached` | no | vacuum/mop phases |
| `cleaning_mode_select` | `select.saros_20_cleaning_mode` | no | mop vs. vacuum+mop (secondary signal) |
| `drying_sensor` | `sensor.saros_20_dock_mop_drying_remaining_time` | no | drying start/end |
| `map_select` | `select.saros_20_selected_map` | no | floor/map |
| `error_sensor` | `sensor.saros_20_vacuum_error` | no | errors during session |

Discovery matches by the Roborock translation keys / entity-id suffixes and by
device class. A missing input only disables the fields that depend on it.

If both energy and power sensors are given, **totals come from the energy
counter** and the **split comes from the power sensor**; the split is scaled so
that it sums to the counter.

Units are read from the entities and normalised (Wh/kWh/MWh, mW/W/kW, m²/ft²,
s/min/h). The integration stores the vacuum and energy sensors by their
entity-registry id, so renaming an entity does not break it.

The energy counter: a drop of more than 10 % is a reset (counted from zero);
a smaller dip is a glitch and ignored. Periods where the power sensor has no
reading get their energy from the counter, as `unknown`; a power sensor that
never reported counts as missing. (Measured on the reference data: power integral
3809 Wh vs. counter 3804 Wh over 20.5 days, < 0.2 % apart.)

---

## 4. Session detection

### 4.1 Start and end

- Session **starts** when the robot enters a cleaning state: `vacuum` state
  `cleaning` (generic) or status `cleaning | manual_mode | *_cleaning`
  (Roborock). Dock work right before it (`washing_the_mop`,
  `attaching_the_mop`, `detaching_the_mop`, `emptying_the_bin`, with only
  momentary `charging` in between, within 30 min) belongs to the session, so
  the start moves back to the first of them.
- The **run part ends** when the robot is docked/charging and does not start
  cleaning again within **30 min** (mid-job returns for mop washing or
  recharging stay inside the same session).
- The **dock part ends** at the latest of: battery reaches full, drying
  remaining time returns to 0 – plus 5 min margin; capped at the next session
  start and at 8 h. Without battery and drying sensors (other brands) it ends
  when consumption has stayed at standby level (≤ 10 W) for 10 min – from the
  power sensor, or from the energy counter's rate over 15 min windows.
- "Full" is 100 %, or the highest level the robot reports if it never reaches
  100 % (at least 90 %). Standby likewise starts at that level.
- States `paused`, `charger_disconnected`, `error` inside a session are counted
  as interruptions, not as session ends. A run of consecutive interruption
  states (e.g. `error` → `paused`) counts once; pauses shorter than 30 s
  (the robot's own momentary stops) are not counted.

### 4.2 Phases and session type

Finding on the reference data: in a "vacuum then mop" job the Saros 20 removes
the mop pads while vacuuming and attaches them for the mop part.
`select.cleaning_mode` follows this but flickers between the value and
`unknown` every ~3 min and shows `vac_and_mop` while docked, so it is only a
secondary signal. `binary_sensor.mop_attached` is clean and is the primary
signal.

- A **mop phase** is a period with `mop_attached = on` lasting **≥ 3 min**
  while the session is running (short pulses at start are the pads being
  detached).
- Everything else in the run part is **vacuum phase**.
- Session type:
  - `vacuum` – no mop phase
  - `mop` – mop phase covers the whole run and cleaning mode reads `mop`
  - `vacuum_and_mop` – mop phase covers the whole run and cleaning mode reads
    `vac_and_mop` (simultaneous), or the model has no cleaning-mode select
    (older Roborocks mop while vacuuming)
  - `vacuum_then_mop` – a vacuum phase followed by a mop phase
  - `unknown` – no phase information available (non-Roborock)
- Fallback without `mop_attached`: a session with mop washes or drying is
  `mop`-family, otherwise `vacuum`.

### 4.3 Area and cleaning time

Finding: the robot **resets `cleaning_area` and `cleaning_time` when the mop
phase starts** – it records the vacuum and mop parts as separate cleanings.
This is also why the robot's own `total_cleaning_count` grows ~2 per
vacuum-then-mop job.

Therefore:

- Session area = **sum of the peaks between resets** (a reset is a drop in the
  value). Area is stored per phase as well.
- Cleaning time is taken from our own timestamps (run part), robot-reported
  time is stored alongside.
- Session count comes from our own detection, **not** from the robot's
  counter.

---

## 5. Energy attribution

Each moment is assigned to one activity; energy is integrated from the power
sensor over 10 s slices (power is a step function between state changes).

| Activity | Condition | Reference values (Saros 20, 20.5 d) |
|---|---|---|
| `standby` | docked, battery 100 %, no drying | 4.6 W, 54 % of all energy |
| `charging` | docked, battery < 100 %, no drying | 32 W avg |
| `charging_drying` | docked, battery < 100 %, drying | 84 W avg |
| `drying` | docked, battery 100 %, drying | 51 W avg |
| `mop_washing` | status `washing_the_mop` | 90 W avg, 1 290 W peaks |
| `bin_emptying` | status `emptying_the_bin` | 318 W avg, 560 W peak |
| `other` | anything else (returning, docking, attaching mop…) | ≈ 0 |

Without a status sensor, docked time is `standby` (power ≤ 10 W) or
`charging`; with an energy counter but no power sensor, standby power is
estimated from the energy used outside sessions.

Session energy = energy during the run part (mid-job washes, emptying) + energy
of the dock part. `charging_drying` is reported as its own activity; for the
"how much does drying cost" figure the charging share is estimated as
battery-% used × learned Wh per % (reference: ≈ 1.25 Wh/%), the rest is drying.

**Readings carried across a gap.** A power reading that does not change for
20 minutes or more is checked against the energy counter over the same time.
If they differ by more than 10 Wh and by more than half, the reading is stale
(typically a power cut that also stopped Home Assistant, so the recorder kept
the last value): that time is treated as a gap, its energy comes from the
counter and the timeline shows no power there.

**Interrupted charging.** If the robot reports `charging_problem`, or the dock
draws under 1 W (or has no reading) for 5 minutes or more in total between the
end of the run and the battery being full, the session is marked
`chargeInterrupted`. Its charging time is still shown, but it is left out of the
learned charging energy and time per battery % and of the battery-health trend.

---

## 6. Session record

Stored by the integration; also the shape the card uses internally. Field
names are camelCase, times are unix seconds (`id` is the start as ISO time).
Mop washes and bin emptyings count transitions into those states.

```json
{
  "id": "2027-01-30T13:22:41Z",
  "start": "2027-01-30T13:22:41Z",
  "run_end": "2027-01-30T14:50:55Z",
  "dock_end": "2027-01-30T17:52:10Z",
  "type": "mop",
  "map": "Upstairs",
  "duration_min": 88.2,
  "robot_cleaning_time_min": 85.0,
  "area_m2": 21.6,
  "phases": [{ "type": "mop", "start": "…", "end": "…", "area_m2": 21.6 }],
  "battery_start": 100, "battery_end": 85, "battery_used_pct": 15,
  "charge_minutes": 51,
  "mop_washes": 3, "bin_emptyings": 1,
  "interruptions": 0, "errors": [],
  "dryingMinutes": 180,
  "energy_wh": { "run": 1.0, "charging": 18.0, "charging_drying": 0, "drying": 128.0,
                 "mop_washing": 33.0, "bin_emptying": 2.0, "total": 180.0 },
  "source": "live"
}
```

`source` is `live` (detected in real time) or `backfill` (rebuilt from recorder
history). Missing inputs give `null` fields.

---

## 7. Derived metrics

Computed per session and as averages per period and per session type:

- **Cleaning speed** m²/h
- **Energy efficiency** Wh/m² and Wh per session
- **Battery use** % per m² and % per hour of cleaning
- **Charging** Wh per battery-% and minutes per battery-%
- **Standby power** W (daily median of standby slices)

Battery-health trend = the battery-use and charging metrics over months; a
rising % per m² or minutes per % at the same type of job indicates an ageing
battery. Standby trend detects dock faults.

---

## 8. Entities created by the integration

The integration creates its own service device, **"<vacuum name> Stats"**, so
its entity ids (`sensor.<vacuum>_stats_*`) never clash with the vacuum's own
sensors. Totals have `state_class` so Home Assistant keeps long-term
statistics.

| Entity (suffix) | Unit | state_class | Notes |
|---|---|---|---|
| `cleanings` | – | total | |
| `cleaning_time` | h | total | |
| `cleaned_area` | m² | total | |
| `energy` | kWh | total | with energy/power sensor |
| `energy_<activity>` | kWh | total | standby and drying enabled by default, others disabled |
| `standby_power` | W | measurement | median of the last 30 complete days |
| `last_cleaning`, `…_type`, `…_duration`, `…_area`, `…_energy`, `…_battery_used` | various | – | |
| `charging_energy_per_battery_percent` | Wh/% | measurement | learned |
| `charging_time_per_battery_percent` | min/% | measurement | learned |

Totals include everything backfilled at installation. Their long-term
statistics start at installation; older history is served to the card from
the integration's own storage (§9), not imported into the recorder.

---

## 9. Storage, updates, API and backfill

- **Storage**: `.storage/vacuum_stats.<entry_id>` keeps every finished
  session (≈ 1 kB each), day buckets (energy by activity, standby hours) and
  the running totals – forever.
- **Updates**: every 5 minutes, and 60 s after the vacuum or its status
  changes. Each update reads recorder history from 12 h before the
  watermark (or from the start of a session still open, however long ago),
  runs the computation, adds sessions that ended after the last stored one,
  have their dock part done before *now − 10 min* and whose run ended more
  than 30 min before that (no further cleaning can merge into them), adds the
  energy between the watermark and *now − 10 min*, and moves the watermark.
  Totals and day energy come from the energy counter; the activity split uses
  a running power→counter scale over all processed history. Day buckets are
  summed unrounded.
  The test suite runs the reference data through in 6 h steps and gets the
  same sessions (±3 Wh) and totals (±2 Wh) as one full run.
- **Backfill on first setup**: reads all history the recorder still has
  (up to 400 days) in one run.
- **Day timelines**: `.storage/vacuum_stats.<entry_id>.timeline` keeps, for
  every local day, the 5-minute mean power (W; null where less than half the
  bin has a reading), the activity bands (start, end, activity) and the short
  peaks the mean hides (readings ≥ 300 W and ≥ 3 × their bin's mean) –
  about 2.5 kB a day. A day is stored once it has ended (by *now − 10 min*);
  on first setup every day the recorder still has is stored. Kept for
  `timeline_days` days (option, default 400). The same `timeline(a, b, step)`
  function runs in TypeScript and Python; both reproduce
  `tests/golden/saros20_timeline_day.json`.
- **WebSocket API**: `vacuum_stats/entries` lists set-up vacuums;
  `vacuum_stats/data` (`vacuum` or `entry_id`) returns sessions, day buckets
  and learned values in the card's `StatsResult` shape – the stored data plus
  a live computation from the watermark to now, so the latest cleaning (even
  one still drying, as in progress) shows at once. Errors: `not_found` (no
  entry for the vacuum), `not_ready` (entry still starting or retrying); the
  card falls back to recorder history and asks again later.
  `vacuum_stats/timeline` (`vacuum` or `entry_id`, `date` YYYY-MM-DD) returns
  one day's timeline: stored, or – for today and days not stored yet –
  computed from the recorder on request; null for days without data.
- **Options**: energy and power sensors, how many days of timelines to keep,
  and each discovered entity, can be changed or switched off afterwards. Only changes are stored: a role left as
  detected keeps following detection, a cleared one is stored as switched off.
- **Renames**: a renamed vacuum or sensor reloads the entry under its new id.

---

## 10. Card

### 10.1 Layout (top to bottom)

1. **Header**: name, period selector (7 d / 30 d / 12 months – this month and
   the 11 before it / all). Month labels carry the year in January and on the
   first bar. With integration data, ‹ range › steps back whole periods
   (7 or 30 days, or 12 calendar months); every section then shows that
   period, and the timeline opens its latest cleaning. Under the name, a live
   status line: the current activity (same rules as §5, from the current
   states; on the dock the card's own words, elsewhere Home Assistant's
   translated status), drying time left, map while cleaning, battery, dock
   power and any error.
2. **Key figures**: sessions, cleaning time, area, energy, Wh per session,
   standby power. Energy tiles hidden without energy data.
3. **Time series**: bars per day or month, switchable between energy (split
   by activity when a power sensor is set), sessions by type, time and area.
   Tapping a day opens it on the timeline (8).
4. **Session list**: date, type, duration, area, energy; tap a row for details
   (phases, battery, washes, energy split).
5. **Energy split** by activity (bar).
6. **Efficiency**: m²/h, Wh/m², Wh per cleaning and battery %/m² per type,
   learned charging energy and time per battery %.
7. **Battery health**: charging minutes per battery % and battery % per m²
   per cleaning over time (most common cleaning type only); the trend
   (first vs. last third) is shown once the cleanings span two months.
8. **Power and activity** (full width): one day at a time, ‹ › to move. The
   5-minute mean power as a line over background colours for what the robot
   was doing; the day's cleanings as bars above it (run solid, dock part
   lighter) with type, map, area and energy; short peaks as markers with
   their value. Pointing at the chart shows the time, power and activity. A
   session's details link to it. Data from the integration, or – without it –
   from the history the card loaded.

A mopping session's details show the estimated drying share: its dock energy
minus battery % used × learned charging Wh per %.

Each section can be hidden in the config.

On a card at least ~720 px wide everything fits on one screen: the time series
and the session list on the left; the power-and-activity timeline and, below it,
tabs for the energy split, efficiency and battery health on the right. Narrower,
the sections are stacked.

### 10.2 Config (YAML and visual editor)

```yaml
type: custom:vacuum-stats-card
entity: vacuum.saros_20          # or the integration's device
period: 30d                      # default period
sections: [kpis, timeseries, sessions, energy, metrics, battery, timeline]
max_width: 1100                  # optional, px
# fallback mode only (no integration):
energy_entity: sensor.dock_plug_energy
power_entity: sensor.dock_plug_power
```

### 10.3 Technical

- TypeScript + Lit, one bundled JS file, own HTML/SVG charts (no chart library).
- Follows Home Assistant theme variables, light and dark.
- Language follows the user's Home Assistant language; English fallback.

---

## 11. Translations

- Integration: `strings.json` + `translations/en.json`, `translations/fi.json`
  (config flow, entity names, session types, activities).
- Card: `src/localize/en.json`, `src/localize/fi.json`; one key set shared by
  the editor and the card.
- Adding a language = adding one file per repo; documented in CONTRIBUTING.

---

## 12. Later (not v0.1)

- Per-room statistics (`current_room` – reliability to be tested)
- Electricity cost (price sensor or fixed price)
- Usage heatmap (weekday × hour)
- Consumables (filter, brushes)
- More brands: verified mappings for Dreame, Ecovacs, Roomba

---

## 13. Testing

- **Reference dataset**: recorder export from the Saros 20, 2027-01-10 →
  (export date), committed as a test fixture. Must be exported before
  2027-02-09, when the recorder (purge_keep_days 30) starts deleting it.
- Expected results from the manual analysis (tolerance in brackets):
  - total energy 3 809 Wh over 20.5 d (±0.5 %), counter 3 804 Wh
  - 14 sessions: 6 with mopping (180–234 Wh), 8 vacuum only (18–91 Wh)
  - standby 4.6 W (±0.1 W)
  - area per vacuum-then-mop session = vacuum part + mop part
    (e.g. 2027-01-14: 33.7 + 27.1 = 60.8 m², matches the robot total)
  - session areas add up to the robot's own lifetime area counter (< 1 m²)
- **Golden results**: `tests/golden/saros20_expected.json` is the full output
  of the reference implementation (TypeScript, `vacuum-stats-card/src/stats`)
  for the reference dataset. The Python implementation must produce the same
  result; any intended change is made in both and the golden file regenerated.
- Integration: pytest with `pytest-homeassistant-custom-component`.
- Card: vitest for the computation module, plus a demo page with the fixture.

---

## 14. Repos and releases

- `github.com/fraatti/vacuum-stats`, `github.com/fraatti/vacuum-stats-card`
- MIT license, `hacs.json`, GitHub Actions: lint, tests, release build.
- Demo of the card on GitHub Pages using the reference dataset.
- Pre-releases first; HACS default list after others have tested.

---

## 15. Phases

1. **Specification** (this document) – review and approve.
2. **Computation logic + reference data** – export the dataset, implement
   session detection and energy attribution as a shared, tested module.
3. **Card v0.1** – fallback mode (recorder history), YAML config, en/fi.
4. **Integration v0.1** – live detection, storage, sensors, backfill.
5. **Polish** – visual editor, auto-discovery in the card, demo page, README,
   pre-release.

Each phase ends with a report before the next one starts.
