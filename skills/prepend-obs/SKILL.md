---
name: prepend-obs
description: "Put the observed days before each forecast init onto the forecast as negative leads (-N to -1 day), copied to every ensemble member, so a rolling window on the step axis can start before the init: a 16-day event that began 10 days before the init is lead -10 of a 16-day window. Use before aggregate-temporal --window on a forecast when scoring events, dry spells or accumulations that run across the init."
license: MIT
compatibility: Requires Python 3.12 and uv.
allowed-tools: Bash(uv run ${CLAUDE_SKILL_DIR}/scripts/prepend_obs.py *)
metadata:
  version: "0.0.1"
  catalog-group: transforms
---

# prepend-obs

Prepends `--days` observed days to every forecast init as leads -N … -1 day. Lead -k holds the obs on init − k days, the same for every member. The forecast leads are unchanged.

## Usage

```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/prepend_obs.py --forecast FC.zarr --obs OBS.zarr --days N [-v NAME] -o OUT.zarr
```

### Arguments
- `--forecast` — daily forecast with init `time` and `step` (one day apart), optionally `number`.
- `--obs` — daily obs on `time`, on the forecast's grid or stations (`coarsen --reference-grid FC.zarr` first).
- `--days` — observed days to put before the first lead. A rolling window of N days needs N − 1: every complete window then holds at least one forecast day, whatever its `--align`.
- `--variable`, `-v` — variable in both inputs. Default: the forecast's first variable.
- `--output`, `-o` — output Zarr.

### Output
- The variable on the forecast's dims, with `step` running from −N days. Attr `prepended_obs_days` is N.
- Obs dates outside the obs record stay NaN; a window covering one is incomplete, so `verify` leaves it out.

### Notes
- Obs are converted to the forecast's units; a rate against a total, or units on one side only, exits 2.
- Both inputs must be daily values of the same period (e.g. mm day-1 means from `aggregate-temporal --period daily`).
- Other forecast variables and step-wise coords such as `step_bounds` are dropped; `aggregation_coverage` is kept, 1 on the observed days.

### Example
```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/prepend_obs.py --forecast ecmwf_daily.zarr --obs chirps_daily.zarr --days 15 -o ecmwf_prepended.zarr
```
Puts the 15 observed days before each ECMWF init in front of its leads. `aggregate-temporal --time-dim step --window '16 day' --align left` on the output then gives 16-day windows starting at leads −15 and later: lead −10 is 10 observed days plus the first 6 forecast days.
