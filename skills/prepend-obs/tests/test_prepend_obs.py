"""Correctness tests for prepend-obs."""

import numpy as np
import pytest
import xarray as xr
from conftest import load_skill, make_forecast, make_gridded, make_point_obs, run_skill, write_zarr


@pytest.fixture(scope="module")
def prepend_obs():
    return load_skill("prepend-obs", "prepend_obs").prepend_obs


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


def test_negative_leads_hold_obs_before_init(tmp_path, prepend_obs):
    fc, obs = _inputs(tmp_path, members=2)
    out = tmp_path / "out.zarr"
    run_skill(prepend_obs, "--forecast", str(fc), "--obs", str(obs), "--days", "3", "-o", str(out))
    ds = xr.open_zarr(out)
    leads = ds["step"].values.astype("timedelta64[D]").astype(int)
    assert list(leads) == [-3, -2, -1, 0, 1, 2]
    # Init 5 Jan: leads -3..-1 are obs from 2, 3, 4 Jan, the same on every member.
    first = ds["precip"].isel(time=0, latitude=0, longitude=0)
    np.testing.assert_allclose(first.values[:, :3], [[2, 3, 4], [2, 3, 4]])
    np.testing.assert_allclose(first.values[:, 3:], 100.0)
    second = ds["precip"].isel(time=1, number=0, latitude=0, longitude=0)
    np.testing.assert_allclose(second.values[:3], [3, 4, 5])
    assert ds["precip"].attrs["prepended_obs_days"] == 3


def test_dates_before_obs_record_stay_nan(tmp_path, prepend_obs):
    fc, obs = _inputs(tmp_path, obs_start="2026-01-03")
    out = tmp_path / "out.zarr"
    run_skill(prepend_obs, "--forecast", str(fc), "--obs", str(obs), "--days", "3", "-o", str(out))
    lead = xr.open_zarr(out)["precip"].isel(time=0, latitude=0, longitude=0).values
    assert np.isnan(lead[0])
    np.testing.assert_allclose(lead[1:3], [3, 4])


def test_obs_converted_to_forecast_units(tmp_path, prepend_obs):
    fc, obs = _inputs(tmp_path)
    ds = xr.open_zarr(obs).load()
    ds["precip"] = ds["precip"] / 1000.0
    ds["precip"].attrs.update(units="m day-1")
    write_zarr(ds, tmp_path / "obs_m.zarr")
    out = tmp_path / "out.zarr"
    run_skill(
        prepend_obs,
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


def test_grid_mismatch_refused(tmp_path, prepend_obs):
    fc, _ = _inputs(tmp_path)
    obs = make_gridded(n_time=10, lats=(1.5, 2.5), lons=(10.0, 11.0))
    write_zarr(obs, tmp_path / "shifted.zarr")
    with pytest.raises(SystemExit) as exc:
        run_skill(
            prepend_obs,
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


def _station_forecast(ids):
    fc = xr.Dataset(
        {"precip": (("time", "step", "point_id"), np.full((1, 3, len(ids)), 100.0))},
        coords={
            "time": [np.datetime64("2026-01-05", "ns")],
            "step": np.arange(3).astype("timedelta64[D]").astype("timedelta64[ns]"),
            "point_id": ids,
        },
    )
    fc["precip"].attrs["units"] = "mm day-1"
    return fc


def test_stations_pair_by_id(tmp_path, prepend_obs):
    obs = make_point_obs(n_time=10, n_points=2)
    obs["precip"][:] = obs["time"].dt.day.values[None, :]
    write_zarr(obs, tmp_path / "obs.zarr")
    write_zarr(_station_forecast(["S0", "S1"]), tmp_path / "fc.zarr")
    out = tmp_path / "out.zarr"
    run_skill(
        prepend_obs,
        "--forecast",
        str(tmp_path / "fc.zarr"),
        "--obs",
        str(tmp_path / "obs.zarr"),
        "--days",
        "2",
        "-o",
        str(out),
    )
    lead = xr.open_zarr(out)["precip"].isel(time=0, point_id=0).values
    np.testing.assert_allclose(lead[:2], [3, 4])


@pytest.mark.parametrize("problem", ["station_order", "repeated_date", "totals_vs_rates"])
def test_mismatched_obs_refused(tmp_path, prepend_obs, problem):
    obs = make_point_obs(n_time=10, n_points=2)
    fc = _station_forecast(["S0", "S1"])
    if problem == "station_order":
        fc = _station_forecast(["S1", "S0"])
    elif problem == "repeated_date":
        obs = xr.concat([obs, obs.isel(time=[3])], dim="time")
    else:
        obs["precip"].attrs["units"] = "mm"
    write_zarr(obs, tmp_path / "obs.zarr")
    write_zarr(fc, tmp_path / "fc.zarr")
    with pytest.raises(SystemExit) as exc:
        run_skill(
            prepend_obs,
            "--forecast",
            str(tmp_path / "fc.zarr"),
            "--obs",
            str(tmp_path / "obs.zarr"),
            "--days",
            "2",
            "-o",
            str(tmp_path / "out.zarr"),
        )
    assert exc.value.code == 2
