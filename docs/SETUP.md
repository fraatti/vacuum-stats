# Setting up Vacuum Stats

*Suomeksi: [SETUP.fi.md](SETUP.fi.md)*

This guide takes you from installation to a dashboard card with your vacuum's statistics. It takes about ten minutes.

## What you need

- **Home Assistant 2025.3 or later.**
- **A robot vacuum in Home Assistant.** Roborock vacuums through the core Roborock integration get the most detail; any `vacuum` entity works with less.
- **Optional: a smart plug that measures the dock's outlet**, with an energy sensor (kWh) and a power sensor (W) – for example a Shelly Plug. Without it you get cleanings, times and areas but no electricity figures.

## 1. Install

Install both parts: the **integration** collects and stores the statistics, the **card** shows them.

### With HACS

1. HACS → ⋮ → **Custom repositories**:
   - add `https://github.com/fraatti/vacuum-stats`, type **Integration**
   - add `https://github.com/fraatti/vacuum-stats-card`, type **Dashboard**
2. Install **Vacuum Stats** and **Vacuum Stats Card**.
3. Restart Home Assistant.

### Manually

1. Copy `custom_components/vacuum_stats` from this repository to `<config>/custom_components/vacuum_stats`.
2. Copy `vacuum-stats-card.js` from the [card's latest release](https://github.com/fraatti/vacuum-stats-card/releases) to `<config>/www/vacuum-stats-card.js`.
3. Settings → Dashboards → ⋮ → **Resources** → **Add resource**: URL `/local/vacuum-stats-card.js`, type **JavaScript module**.
4. Restart Home Assistant.

## 2. Connect the integration to your vacuum

Installing does not connect anything yet. Add the integration once per vacuum:

1. Settings → Devices & services → **Add integration** → **Vacuum Stats**.
2. Choose the **vacuum**.
3. If the dock's outlet is measured, choose its **energy sensor (kWh)** and **power sensor (W)**. The energy sensor gives the totals; the power sensor splits them into standby, charging, mop washing, mop drying and bin emptying.
4. **Submit.**

<img src="images/setup-dialog.png" width="420" alt="The Vacuum Stats setup dialog with the vacuum, an energy sensor and a power sensor selected">

The rest of the vacuum's entities – status, battery, cleaning area and time, mop attached, cleaning mode, mop drying time, map and errors – are found automatically on the vacuum and its dock.

## 3. What happens next

Right after you submit, the integration reads all the history Home Assistant still keeps (by default 10 days; `recorder: purge_keep_days` sets it) and rebuilds the cleanings from it. From then on it records every cleaning permanently, independent of the recorder.

It creates a device **"<vacuum name> Stats"** with these sensors:

<img src="images/device-sensors.png" width="520" alt="The Saros 20 Stats device page with its sensors: cleanings, cleaning time, cleaned area, energy, standby power, last cleaning and charging figures">

| Sensor | Meaning |
|---|---|
| Cleanings, Cleaning time, Cleaned area | Totals since the earliest history |
| Energy, Energy standby, Energy mop drying… | Energy totals, split by activity (four more activities are disabled by default) |
| Standby power | Median power on the dock with nothing to do, last 30 days |
| Last cleaning … | End time, type, duration, area, energy and battery used of the latest cleaning |
| Charging energy / time per battery percent | Learned from your cleanings; a rising trend over months means the battery is ageing |

The totals have long-term statistics, so they also work in statistics graphs and – as an individual device – in the **Energy dashboard**.

## 4. Change settings later

Settings → Devices & services → Vacuum Stats → ⚙ **Configure**:

<img src="images/options-dialog.png" width="380" alt="The Vacuum Stats settings dialog listing the energy and power sensors and every detected entity">

- Change or remove the energy and power sensors.
- Set how many days of power-and-activity timelines are kept (default 400).
- Replace any detected entity, or clear it to stop using it. Entities you leave as they are keep following the automatic detection.

Saving reloads the integration; the stored statistics stay. Renaming the vacuum or the sensors needs no changes here. To use another vacuum, add the integration again for it.

## 5. Add the card

1. Open a dashboard → ✏ **Edit** → **Add card** → **By card** → search **Vacuum Stats Card**.
2. Choose the **vacuum**. With the integration set up, nothing else is needed – the card gets everything from it.
3. Optionally set a title, the default period, how many cleanings the list shows, a maximum width and which sections to show.

<img src="images/card-editor.png" width="360" alt="The card editor: vacuum, title, default period, cleanings in the list, maximum width, energy and power sensors and the sections to show">

**On a computer**, give the card room: from about 720 px wide it fits on one screen – the bars and cleanings on the left, the timeline and the *Energy by activity*, *Efficiency* and *Battery health* tabs on the right. Put it in a view of type **Panel (single card)** (edit the view → *View type*) and set **Maximum width**, for example 1100 px, so it does not stretch across the whole screen. On a phone it stays one column.

<img src="images/card-desktop.png" alt="The card on a computer in two columns, 1100 px wide">

The energy and power fields in the card editor are only used when the integration is **not** installed; then the card computes everything from the recorder history in the browser.

## 6. What the card shows

**Now** – under the name, a line tells what the robot is doing at this moment (cleaning, returning, charging, mop drying with the time left…) with its map, battery level, the dock's power and any error. The coloured dot uses the same colours as the timeline.

**Key figures and energy over time** – cleanings, time, area, energy, energy per cleaning and standby power for 7 days, 30 days, 12 months or everything. The bars split each day's energy by activity – standby, charging, charging and drying, mop drying, mop washing, bin emptying – so a mopping day stands out at once. Switch them to cleanings, time or area. Tap a day to open it on the timeline below. The ‹ › buttons next to the period step back to earlier weeks, 30-day periods or years – the integration keeps every cleaning and day, so you can go back as far as it has recorded; the button between them returns to the current period.

<img src="images/card-overview.png" width="420" alt="The robot's current status under its name, ‹ › period navigation, key figures and daily energy bars split by activity">

**Cleanings** – every cleaning with its type, map, duration, area and energy. Tap one for its phases (vacuuming → mopping), battery, charging time, mop washes, drying time and the estimated drying share, interruptions and its energy by activity. The latest cleaning shows at once, even while the dock is still drying the mop.

<img src="images/card-session-details.png" width="420" alt="The cleaning list with the latest mopping opened: phases, battery, charging, drying, mop washes and an energy split">

**Energy by activity, efficiency and battery health** – where the electricity goes; m²/h, Wh/m² and Wh per cleaning for each cleaning type; and battery health over time. The battery trend appears once two months of cleanings are recorded.

<img src="images/card-energy-efficiency-battery.png" width="420" alt="Energy by activity bars, the efficiency table per cleaning type and two battery health charts">

**Power and activity** – one day at a time, at the bottom of the card. The line is the dock's power (5-minute average) and the background colour shows what the robot was doing: cleaning, charging, washing or drying the mop, emptying the bin. The day's cleanings are bars above it (the run solid, the dock work after it lighter) with their type, map, area and energy. Short spikes the average hides – bin emptying about 500 W, mop washing about 1.3 kW – are marked with their value. Point at the chart to read the time, power and activity; move between days with ‹ ›, or open a cleaning's day from its details (*Show on the timeline*). While the robot is out cleaning, the dock draws nothing: the electricity is used afterwards, for charging.

<img src="images/card-timeline.png" alt="A day's power line over coloured activity bands: a vacuuming in the morning with a 518 W bin-emptying peak and charging after it, and a mopping in the afternoon with a 1.3 kW mop-washing peak, charging with drying and three hours of mop drying at about 50 W">

The integration keeps these day timelines for 400 days by default (about 2.5 kB a day); change it under *Keep timelines (days)* in its settings. Without the integration the card can show only the days Home Assistant still keeps in its history.

The card follows your Home Assistant language (English and Finnish).

## Power cuts and an unplugged dock

Nothing needs to be done. Totals always follow the plug's own energy counter, so a power cut or a Home Assistant restart does not add or lose energy. If Home Assistant was down too, the last power reading is not carried through the gap: that time shows as empty on the timeline. If the dock had no power while the robot should have been charging, the cleaning's details say *interrupted – not used for battery health*, and it is left out of the battery figures. Tip: set the smart plug to switch back on after a power cut.

## Troubleshooting

| What you see | What to do |
|---|---|
| The card says "computed from Home Assistant history" | The integration is not installed or not set up for this vacuum: the card's note links to the guide or to **Set it up**. Right after a restart Home Assistant may still be starting – the card asks again on its next refresh. |
| No energy figures | Add the energy and power sensors in the integration's settings. Energy is counted from then on. |
| No vacuuming/mopping split, area or battery figures | The vacuum does not provide those entities, or they were not found: choose them in the integration's settings. |
| Sensors show "unknown" right after setup | There is no history yet. They fill in after the first cleaning. |
| Numbers look wrong after a change or a fault | On the **<vacuum name> Stats** device, press **Rebuild statistics** (under *Configuration*). It computes everything again from the history Home Assistant still keeps; older statistics stay as they are. |

## Removing

1. **Remove the integration's entry first:** Settings → Devices & services → Vacuum Stats → ⋮ → **Delete**. This deletes its stored cleanings, days and day timelines (the files `.storage/vacuum_stats.<id>` and `.storage/vacuum_stats.<id>.timeline`), and Home Assistant removes its device and sensors.
2. **Remove the card** from your dashboards.
3. **Remove the code.**
   - Installed with HACS: HACS → Vacuum Stats → ⋮ → **Remove**, and the same for Vacuum Stats Card. HACS deletes the files and the card's dashboard resource.
   - Installed manually: delete the folder `custom_components/vacuum_stats` and the file `www/vacuum-stats-card.js`, and remove the resource under Settings → Dashboards → ⋮ → Resources.
4. Restart Home Assistant.

The long-term statistics that Home Assistant's recorder kept for the sensors (the history graphs) are not deleted automatically, like with any integration. If you want them gone too, open Developer tools → **Statistics**: they are listed as no longer provided, with a **Fix issue** button that deletes them.

If you remove the code before the entry, the entry stays behind as "not loaded" with its stored files; install the integration again and delete the entry, or delete those two files by hand.
