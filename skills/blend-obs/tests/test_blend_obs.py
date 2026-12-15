"""Correctness tests for blend-obs."""

import numpy as np
import pytest
import xarray as xr
from conftest import load_skill, make_forecast, make_gridded, run_skill, write_zarr


@pytest.fixture(scope="module")
def blend_obs():
    return load_skill("blend-obs", "blend_obs").blend_obs


def _inputs(tmp_path, members=None, obs_start="2026-01-01"):
    fc = xr.concat(
        [
            make_forecast(name="precip", init=init, n_step=3, fill=100.0, members=members)
            for init in ("2026-01-05", "2026-01-06")
        ],
        dim="time",
    )
    fc["precip"].attrs["units"] = "mm day-1"
    obs = make_gridded(n_time=10, lats=(1.0, 2.0), lons=(10.0, 11.0), start=obs_start)
    # Each obs day holds its day of month, so a lead's value names the date it came from.
    obs["precip"][:] = obs["time"].dt.day.values[:, None, None].astype(float)
    return write_zarr(fc, tmp_path / "fc.zarr"), write_zarr(obs, tmp_path / "obs.zarr")


def test_negative_leads_hold_obs_before_init(tmp_path, blend_obs):
    fc, obs = _inputs(tmp_path, members=2)
    out = tmp_path / "out.zarr"
    run_skill(blend_obs, "--forecast", str(fc), "--obs", str(obs), "--days", "3", "-o", str(out))
    ds = xr.open_zarr(out)
    leads = ds["step"].values.astype("timedelta64[D]").astype(int)
    assert list(leads) == [-3, -2, -1, 0, 1, 2]
    # Init 5 Jan: leads -3..-1 are obs from 2, 3, 4 Jan, the same on every member.
    first = ds["precip"].isel(time=0, latitude=0, longitude=0)
    np.testing.assert_allclose(first.values[:, :3], [[2, 3, 4], [2, 3, 4]])
    np.testing.assert_allclose(first.values[:, 3:], 100.0)
    second = ds["precip"].isel(time=1, number=0, latitude=0, longitude=0)
    np.testing.assert_allclose(second.values[:3], [3, 4, 5])
    assert ds["precip"].attrs["blended_obs_days"] == 3


def test_dates_before_obs_record_stay_nan(tmp_path, blend_obs):
    fc, obs = _inputs(tmp_path, obs_start="2026-01-03")
    out = tmp_path / "out.zarr"
    run_skill(blend_obs, "--forecast", str(fc), "--obs", str(obs), "--days", "3", "-o", str(out))
    lead = xr.open_zarr(out)["precip"].isel(time=0, latitude=0, longitude=0).values
    assert np.isnan(lead[0])
    np.testing.assert_allclose(lead[1:3], [3, 4])


def test_obs_converted_to_forecast_units(tmp_path, blend_obs):
    fc, obs = _inputs(tmp_path)
    ds = xr.open_zarr(obs).load()
    ds["precip"] = ds["precip"] / 1000.0
    ds["precip"].attrs.update(units="m day-1")
    write_zarr(ds, tmp_path / "obs_m.zarr")
    out = tmp_path / "out.zarr"
    run_skill(
        blend_obs,
        "--forecast",
        str(fc),
        "--obs",
        str(tmp_path / "obs_m.zarr"),
        "--days",
        "1",
        "-o",
        str(out),
    )
    lead = xr.open_zarr(out)["precip"].isel(time=0, latitude=0, longitude=0).values
    np.testing.assert_allclose(lead[0], 4.0)


def test_grid_mismatch_refused(tmp_path, blend_obs):
    fc, _ = _inputs(tmp_path)
    obs = make_gridded(n_time=10, lats=(1.5, 2.5), lons=(10.0, 11.0))
    write_zarr(obs, tmp_path / "shifted.zarr")
    with pytest.raises(SystemExit) as exc:
        run_skill(
            blend_obs,
            "--forecast",
            str(fc),
            "--obs",
            str(tmp_path / "shifted.zarr"),
            "--days",
            "2",
            "-o",
            str(tmp_path / "out.zarr"),
        )
    assert exc.value.code == 2
