# Test data

## `fixtures/saros20_sample.json`

Home Assistant recorder export (format `vacuum-stats-fixture/1`):

- Roborock Saros 20 via the core `roborock` integration – all sensor,
  binary_sensor, select, switch and vacuum entities of the robot and its dock
- Shelly Plug S Gen3 on the dock's outlet – power (W) and energy (kWh)
- 2027-01-10 20:40 → 2027-01-31 15:36 (Europe/Helsinki), 48 386 state
  changes, plus hourly long-term statistics of the energy, power and robot
  lifetime counters

`states` maps entity ids to `[unix_seconds, state]` pairs.

## `golden/saros20_expected.json`

Expected output of the computation for the fixture above, produced by the
reference implementation in
[vacuum-stats-card](https://github.com/fraatti/vacuum-stats-card)
(`npm run golden`). Both implementations are tested against it.
