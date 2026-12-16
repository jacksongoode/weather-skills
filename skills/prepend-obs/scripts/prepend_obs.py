# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "pandas",
#   "weather-skills-core>=0.4.2",
# ]
# ///
"""Put observed days before each forecast init as negative leads, so windows can start before the init."""

import sys

from weather_skills_core import Dataset, UsageError, weather_skill
from weather_skills_core.units import (
    AGGREGATION_COVERAGE_COORD,
    AGGREGATION_PERIOD_ATTR,
    data_interval_of,
    dequantify_dataset,
    ureg,
)

# Auto-populated by the version-bump CI workflow. Do not edit manually.
_SKILL_VERSION = "0.0.1"


@weather_skill(
    name="prepend-obs",
    version=_SKILL_VERSION,
)
@weather_skill.argument("--forecast", type=Dataset("any"), required=True)
@weather_skill.argument("--obs", type=Dataset("any"), required=True)
@weather_skill.argument(
    "--days",
    type=int,
    required=True,
    help="Observed days to put before the first lead (a window of N days needs N-1).",
)
@weather_skill.argument("--variable", "-v", help="Variable in both inputs (default: the first).")
def prepend_obs(forecast, obs, days, variable, **kwargs):
    """Put observed days before each forecast init as negative leads, so windows can start before the init."""
    import numpy as np
    import pandas as pd
    import xarray as xr

    if days < 1:
        raise UsageError(f"--days must be at least 1; got {days}")
    name = variable or next(iter(forecast.data_vars), None)
    if name not in forecast.data_vars or name not in obs.data_vars:
        raise UsageError(
            f"variable {name!r} must be in both inputs (forecast: {list(forecast.data_vars)}, "
            f"obs: {list(obs.data_vars)}); rename one with edit-coords first"
        )
    # dequantify_dataset keeps the standard spelling (mm day-1, not millimeter / day).
    fc = dequantify_dataset(forecast)[name]
    truth = obs[name]
    if "time" in fc.coords and fc["time"].ndim == 0:
        fc = fc.expand_dims("time")
    if "step" not in fc.dims or "time" not in fc.dims:
        raise UsageError(f"--forecast needs init time and step dims; {name!r} has {list(fc.dims)}")
    if "time" not in truth.dims or "step" in truth.dims:
        raise UsageError(f"--obs needs a time dim and no step dim; {name!r} has {list(truth.dims)}")
    one_day = np.timedelta64(1, "D")
    steps = fc["step"].values.astype("timedelta64[ns]")
    if steps.size > 1 and not (np.diff(steps) == one_day).all():
        raise UsageError(
            "--forecast steps must be one day apart; run aggregate-temporal --period daily "
            "--time-dim step first"
        )
    for role, ds in (("--forecast", forecast), ("--obs", obs)):
        interval = data_interval_of(ds)
        if interval and pd.Timedelta(interval) != pd.Timedelta("1D"):
            raise UsageError(
                f"{role} holds {interval} samples; both inputs must be daily "
                "(aggregate-temporal --period daily)"
            )
    period_fc = fc.attrs.get(AGGREGATION_PERIOD_ATTR)
    period_obs = truth.attrs.get(AGGREGATION_PERIOD_ATTR)
    if period_fc and period_obs and ureg.Quantity(period_fc) != ureg.Quantity(period_obs):
        raise UsageError(
            f"--forecast values cover {period_fc!r} but --obs values {period_obs!r}; "
            "aggregate both onto daily values first"
        )

    # Same grid or stations: every non-time dim the obs has must match the forecast exactly.
    for d in truth.dims:
        if d == "time":
            continue
        if d not in fc.dims:
            raise UsageError(f"--obs has dim {d!r} the forecast lacks; select or drop it first")
        a, b = np.asarray(fc[d].values), np.asarray(truth[d].values)
        numeric = a.dtype.kind in "fiu" and b.dtype.kind in "fiu"
        if a.shape != b.shape or not (
            np.allclose(a, b, atol=1e-6) if numeric else np.array_equal(a, b)
        ):
            raise UsageError(
                f"--obs {d} labels differ from the forecast's; put the obs on the forecast "
                "grid first (coarsen --reference-grid <forecast.zarr>)"
            )
        truth = truth.assign_coords({d: fc[d].values})

    units = forecast[name].pint.units
    if (units is None) != (truth.pint.units is None):
        raise UsageError("--forecast and --obs must both carry units (or neither)")
    if units is not None:
        if truth.pint.units.dimensionality != units.dimensionality:
            raise UsageError(
                f"--obs ({truth.pint.units:~}) cannot be converted to the forecast's units "
                f"({units:~}); compare rates with rates or totals with totals"
            )
        truth = truth.pint.to(units).pint.dequantify()
    if not truth.get_index("time").is_unique:
        raise UsageError("--obs has repeated dates; keep one value per date first")

    # Lead -k pairs with the obs on init - k days; a date outside the obs record stays NaN.
    leads = steps[0] - one_day * np.arange(days, 0, -1)
    valid = fc["time"].values[:, None] + leads[None, :]
    pos = pd.Index(truth["time"].values).get_indexer(valid.ravel()).reshape(valid.shape)
    if (pos < 0).all():
        raise UsageError(
            f"no obs date falls in the {days} days before any init "
            f"({valid.min()} … {valid.max()}); fetch obs covering them"
        )
    picked = truth.drop_vars(
        [c for c in truth.coords if c != "time" and "time" in truth[c].dims]
    ).isel(time=xr.DataArray(np.maximum(pos, 0), dims=("init", "step")))
    picked = picked.drop_vars("time").rename(init="time")
    picked = picked.where(xr.DataArray(pos >= 0, dims=("time", "step")))
    picked = picked.assign_coords(time=fc["time"].values, step=leads)
    if "number" in fc.dims:
        picked = picked.expand_dims(number=fc["number"].values)
    missing = int((pos < 0).sum())
    if missing:
        print(
            f"prepend-obs: {missing} of {pos.size} (init, lead) dates are outside the obs "
            "record and stay NaN",
            file=sys.stderr,
        )

    # Step-wise coords (bounds, coverage) describe forecast leads only; observed days are whole.
    coverage = None
    if AGGREGATION_COVERAGE_COORD in fc.coords and fc[AGGREGATION_COVERAGE_COORD].dims == ("step",):
        coverage = np.concatenate([np.ones(days), fc[AGGREGATION_COVERAGE_COORD].values])
    fc = fc.drop_vars([c for c in fc.coords if c != "step" and "step" in fc[c].dims])
    out = xr.concat([picked.transpose(*fc.dims), fc], dim="step", join="exact")
    if coverage is not None:
        out = out.assign_coords({AGGREGATION_COVERAGE_COORD: ("step", coverage)})
    out.attrs = dict(fc.attrs)
    out.attrs["prepended_obs_days"] = days
    out.name = name
    result = out.to_dataset()
    result["step"].attrs = dict(forecast["step"].attrs)
    result["time"].attrs = dict(forecast["time"].attrs)
    print(
        f"prepend-obs: {name!r} leads {leads[0].astype('timedelta64[D]')} to "
        f"{leads[-1].astype('timedelta64[D]')} from obs, then the forecast",
    )
    return result


if __name__ == "__main__":
    prepend_obs()
