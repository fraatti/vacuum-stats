# Vacuum Stats

A Home Assistant integration that keeps a permanent record of your robot vacuum's cleanings and electricity use.

It detects every cleaning as it happens – when, how long, how much area, vacuuming or mopping – and, if the dock's outlet is measured (for example with a smart plug), how much energy the cleaning, charging, mop washing, mop drying and standby use. Totals are sensors with long-term statistics; the full history is shown by the [Vacuum Stats Card](https://github.com/fraatti/vacuum-stats-card).

Built for **Roborock** (core integration) first. Other vacuums work with less detail.

> **Status: pre-release (0.1.0-beta).** Tested with a Roborock Saros 20 and a Shelly Plug S Gen3 on the dock.

<img src="docs/images/card-desktop.png" alt="The Vacuum Stats Card on a computer: key figures, energy over time, the cleaning list, energy by activity, efficiency per cleaning type and battery health">

**New here? Follow the [setup guide](docs/SETUP.md) – [käyttöönotto-ohje suomeksi](docs/SETUP.fi.md).** It walks through installation, connecting the vacuum, the settings and the card, with pictures.

## Why

The vacuum's own app shows little history, and Home Assistant's recorder forgets detailed states after a few days. Measured on a Saros 20 over three weeks:

| | |
|---|---|
| Standby on the dock | 4.6 W – about half of all energy |
| Vacuuming only | ≈ 40 Wh per cleaning, 31 m²/h |
| Vacuum, then mop (with 3 h drying) | ≈ 220 Wh per cleaning, of which drying ≈ 150 Wh |
| Charging | 1.2 Wh and 2.3 min per battery percent |

## Installation

### HACS

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/fraatti/vacuum-stats`, type **Integration**.
2. Install **Vacuum Stats** and restart Home Assistant.

### Manual

Copy `custom_components/vacuum_stats` to `<config>/custom_components/vacuum_stats` and restart Home Assistant.

## Setup

The [setup guide](docs/SETUP.md) has every step with pictures. In short – Settings → Devices & services → **Add integration** → **Vacuum Stats**:

<img src="docs/images/setup-dialog.png" width="380" alt="The setup dialog: vacuum, energy sensor and power sensor">


- **Vacuum** – the vacuum entity.
- **Energy sensor** (optional) – kWh counter on the dock's outlet. Totals come from it.
- **Power sensor** (optional) – W on the dock's outlet. Needed to split energy by activity.

The vacuum's related entities (status, battery, cleaning area and time, mop attached, cleaning mode, mop drying time, selected map, errors – on the vacuum and its dock) are found automatically. They can be changed or switched off later under **Configure**.

On the first start the integration reads all history the recorder still has and rebuilds the cleanings from it. Afterwards it updates every 5 minutes and a minute after the vacuum changes state. The card gets the latest cleaning at once, even while the dock is still drying the mop; it is stored for good when the dock has finished.

Renaming the vacuum or the energy sensors does not break anything: they are stored by their registry id.

## Entities

A service device **"<vacuum name> Stats"** with:

| Entity | Unit | |
|---|---|---|
| Cleanings | – | total |
| Cleaning time | h | total |
| Cleaned area | m² | total |
| Energy | kWh | total (energy/power sensor needed) |
| Energy standby / charging / charging and drying / mop drying / mop washing / bin emptying | kWh | totals; standby and drying enabled by default |
| Standby power | W | median of the last 30 days |
| Last cleaning, … type, … duration, … area, … energy, … battery used | | |
| Charging energy / time per battery percent | Wh/%, min/% | learned; a rising trend means an ageing battery |
| Rebuild statistics (button, under *Configuration*) | | computes everything again from the recorder; older statistics stay |

The totals work in Home Assistant's statistics graphs and the energy dashboard (as an individual device).

## How it works

- **Cleanings** start at the first cleaning state (including dock work right before it, like pre-washing the mop) and end when the dock has finished: battery full and mop dry. Returns to the dock that are followed by more cleaning within 30 minutes stay in the same cleaning.
- **Vacuuming and mopping phases** come from the "mop attached" sensor – the Saros 20 removes its mop pads while vacuuming.
- **Area** is the sum of the robot's area counter between resets: the robot records the vacuum and mop parts separately.
- **Energy** totals come from the plug's energy counter, so they always match it. The power sensor splits them by activity (standby, charging, drying, mop washing, bin emptying). Units are read from the sensors (Wh or kWh, W or kW), short dips of the counter are ignored and gaps in the power sensor are filled from the counter.
- **Battery**: robots that never report 100 % are handled – the highest level they reach counts as full.
- **Power cuts and an unplugged dock**: a power reading left unchanged across a gap in the recorder (for example a power cut that also stopped Home Assistant) is checked against the energy counter and dropped if they disagree, so a cut never shows as hours of consumption. A cleaning whose charging was interrupted (the dock without power, or a charging problem) is marked and left out of the learned charging figures and the battery trend.
- **Day timelines**: for every day the integration also keeps the dock's power (5-minute average), what the robot was doing and the short peaks (bin emptying, mop washing), so the card can draw any day long after the recorder has forgotten it. 400 days by default, about 2.5 kB a day; set under **Configure**.

Everything is computed locally from your own recorder history. The rules are in the [specification](docs/SPEC.md); the same computation runs in the card (TypeScript) and here (Python), and both are tested against the same [reference dataset](tests/README.md).

<img src="docs/images/card-timeline.png" alt="The card's power-and-activity timeline for one day, drawn from the stored day timeline">

## Roborock models

The entities are found by the keys the core Roborock integration gives them, so renamed entities are found too. What you get depends on what the model and its dock report:

| Model group | Detected automatically |
|---|---|
| Robots on Roborock's main protocol (S, Q, Qrevo and Saros series) | Status, battery, cleaning area and time, errors, map. Vacuum/mop phases from "mop attached" on models that lift or remove their mops |
| … with a washing/drying dock | Also mop washes, bin emptying and mop drying, and their energy |
| Newer Q7 series (B01 protocol) | Fewer sensors in Home Assistant: cleanings and times from the vacuum entity, energy per cleaning from the plug |

Robots that mop while vacuuming and have no cleaning-mode selector are recorded as "vacuum and mop". Only the Saros 20 has been tested so far – reports from other models are welcome.

## Other vacuums

With only a `vacuum` entity you get cleanings, times and – with an energy or power sensor – energy per cleaning; the dock part ends when consumption returns to standby level. Vacuuming/mopping, area, battery and the energy split need the corresponding sensors. Mappings for other brands are welcome.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install pytest-homeassistant-custom-component ruff
ruff check custom_components tests && pytest
```

## License

[MIT](LICENSE)
