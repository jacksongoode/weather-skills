"""Correctness tests for densify."""

import numpy as np
import pytest
import xarray as xr
from conftest import load_skill, make_forecast, run_skill, write_zarr


@pytest.fixture(scope="module")
def densify():
    return load_skill("densify", "densify").densify


def _forecast(tmp_path, inits=("2026-01-01", "2026-01-04")):
    runs = []
    for n, init in enumerate(inits):
        ds = make_forecast(name="precip", init=init, n_step=4, members=2)
        # Run n, lead L holds 10 n + L, so a value names its run and lead.
        ds["precip"][:] = (10 * n + np.arange(4))[None, :, None, None]
        runs.append(ds)
    return write_zarr(xr.concat(runs, dim="time"), tmp_path / "fc.zarr")


def test_missing_days_take_latest_run_at_same_valid_date(tmp_path, densify):
    out = tmp_path / "out.zarr"
    run_skill(densify, "-i", str(_forecast(tmp_path)), "-o", str(out))
    ds = xr.open_zarr(out)
    assert ds.sizes["time"] == 4
    values = ds["precip"].isel(number=0, latitude=0, longitude=0).values
    # 1 Jan is run 0; 2 and 3 Jan reuse run 0 shifted by 1 and 2 days; 4 Jan is run 1.
    np.testing.assert_allclose(values[0], [0, 1, 2, 3])
    np.testing.assert_allclose(values[1], [1, 2, 3, np.nan])
    np.testing.assert_allclose(values[2], [2, 3, np.nan, np.nan])
    np.testing.assert_allclose(values[3], [10, 11, 12, 13])
    src = ds["source_init"].values.astype("datetime64[D]").astype(str)
    assert list(src) == ["2026-01-01", "2026-01-01", "2026-01-01", "2026-01-04"]


def test_mixed_run_hours_refused(tmp_path, densify):
    fc = xr.open_zarr(_forecast(tmp_path)).load()
    fc = fc.assign_coords(time=fc["time"].values + np.array([0, 12], dtype="timedelta64[h]"))
    write_zarr(fc, tmp_path / "mixed.zarr")
    with pytest.raises(SystemExit) as exc:
        run_skill(densify, "-i", str(tmp_path / "mixed.zarr"), "-o", str(tmp_path / "o.zarr"))
    assert exc.value.code == 2
