---
name: densify
description: "Give a forecast archive an init on every day between its first and last run: a day with no run takes the latest earlier run's leads for the same valid dates (a run 2 days old supplies lead 0 from its lead 2), so every day is scored with the forecast that was current then. Use before verify when forecasts run only some days of the week (ECMWF extended range twice a week) and every day should count as an init."
license: MIT
compatibility: Requires Python 3.12 and uv.
allowed-tools: Bash(uv run ${CLAUDE_SKILL_DIR}/scripts/densify.py *)
metadata:
  version: "0.0.1"
  catalog-group: transforms
---

# densify

Writes one init per day from the first run to the last. A day with a run keeps it; a day without one takes the latest earlier run, shifted so each lead keeps its valid date: lead L on that day is the run's lead L + its age in days. Leads past the end of the older run are NaN.

## Usage

```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/densify.py -i FC.zarr -o DENSE.zarr
```

### Arguments
- `--input`, `-i` — forecast with init `time` (at least two runs, all at one run hour) and `step` one day apart, optionally `number`.
- `--output`, `-o` — output Zarr.

### Output
- Every variable on daily inits, same steps. `source_init` (on `time`) is the run each day's values come from.
- `aggregation_coverage` on `step` becomes a (`time`, `step`) coord following the shift; leads past the older run have 0.
- Step-wise coords such as `step_bounds` are dropped.

### Notes
- Densify after daily aggregation on `step` and before `prepend-obs` and rolling windows, so each daily init gets its own observed lookback.
- Densified inits repeat values of real runs: pooled scores weigh each run by the days it was the latest, and samples are not independent.

### Example
```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/densify.py -i ecmwf_er_daily.zarr -o ecmwf_er_dense.zarr
```
Turns the twice-weekly ECMWF extended-range runs into daily inits, each day using the most recent run.
