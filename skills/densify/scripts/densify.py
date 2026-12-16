# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "pandas",
#   "weather-skills-core>=0.4.2",
# ]
# ///
"""Give a forecast an init on every day: a day without a run takes the latest earlier run's leads for the same valid dates."""

from weather_skills_core import Dataset, UsageError, weather_skill
from weather_skills_core.units import AGGREGATION_COVERAGE_COORD

# Auto-populated by the version-bump CI workflow. Do not edit manually.
_SKILL_VERSION = "0.0.1"


@weather_skill(
    name="densify",
    version=_SKILL_VERSION,
)
@weather_skill.argument("-i", "--input", type=Dataset("any"), required=True)
def densify(ds, **kwargs):
    """Give a forecast an init on every day: a day without a run takes the latest earlier run's leads for the same valid dates."""
    import numpy as np
    import pandas as pd
    import xarray as xr

    if "time" not in ds.dims or "step" not in ds.dims:
        raise UsageError(f"--input needs init time and step dims; it has {list(ds.dims)}")
    inits = ds["time"].values
    if inits.dtype.kind != "M":
        raise UsageError("init times must be standard datetimes (not cftime)")
    if inits.size < 2 or not (np.diff(inits) > np.timedelta64(0, "ns")).all():
        raise UsageError("need at least two inits, strictly increasing")
    one_day = np.timedelta64(1, "D")
    if ((inits - inits[0]) % one_day != np.timedelta64(0, "ns")).any():
        raise UsageError("inits must be whole days apart (one run hour); select one run hour first")
    steps = ds["step"].values.astype("timedelta64[ns]")
    if steps.size > 1 and not (np.diff(steps) == one_day).all():
        raise UsageError(
            "steps must be one day apart; run aggregate-temporal --period daily --time-dim step first"
        )

    days = pd.date_range(inits[0], inits[-1], freq="D").values
    # Each day's latest run on or before it, and how many days old that run is.
    source = np.searchsorted(inits, days, side="right") - 1
    age = ((days - inits[source]) // one_day).astype(int)
    # Lead L on day d is lead L + age of the source run: the same valid date.
    lead_pos = np.arange(steps.size)[None, :] + age[:, None]
    inside = lead_pos < steps.size
    out = ds.drop_vars([c for c in ds.coords if c not in ds.dims and "step" in ds[c].dims])
    out = out.isel(
        time=xr.DataArray(source, dims="time"),
        step=xr.DataArray(np.minimum(lead_pos, steps.size - 1), dims=("time", "step")),
    )
    out = out.where(xr.DataArray(inside, dims=("time", "step")))
    out = out.assign_coords(time=days, step=steps)
    out = out.assign_coords(source_init=("time", inits[source]))
    out["source_init"].attrs["long_name"] = "init of the run each row's values come from"
    if AGGREGATION_COVERAGE_COORD in ds.coords and ds[AGGREGATION_COVERAGE_COORD].dims == ("step",):
        cov = ds[AGGREGATION_COVERAGE_COORD].values[np.minimum(lead_pos, steps.size - 1)]
        out = out.assign_coords(
            {AGGREGATION_COVERAGE_COORD: (("time", "step"), np.where(inside, cov, 0.0))}
        )
    out["time"].attrs = dict(ds["time"].attrs)
    out["step"].attrs = dict(ds["step"].attrs)
    for name in out.data_vars:
        out[name].attrs = dict(ds[name].attrs)
    filled = int((age > 0).sum())
    print(
        f"densify: {days.size} daily inits from {inits.size} runs; {filled} days take an "
        "earlier run's leads"
    )
    return out


if __name__ == "__main__":
    densify()
