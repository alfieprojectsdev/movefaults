"""The interim fit from files to files, as the console's worker runs it."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pymap3d
import pytest
from click.testing import CliRunner
from pogf_geodetic_suite.modeling import interseismic_run as ir
from pogf_geodetic_suite.modeling.cli import group

LON0, LAT0, AZIMUTH = 124.6, 11.1, 60.0
X = np.array([-120, -90, -60, -40, -25, -12, -4, 3, 9, 20, 35, 55, 80, 110.0])
SETTINGS = {
    "azimuth_deg": AZIMUTH, "origin_lonlat": [LON0, LAT0], "halfwidth_km": 30, "reach_km": 150,
    "x0_km": 3, "literature_depth_km": [15, 10, 25], "n_samples": 100, "seed": 1,
}  # fmt: skip


def field(x=X, rate=30.0, depth=12.0, plate=(-20.0, 7.0)):
    """Stations on the profile, moving across it with a left-lateral fault, plus a plate."""
    a = np.radians(AZIMUTH)
    lat, lon, _ = pymap3d.enu2geodetic(
        x * 1e3 * np.sin(a), x * 1e3 * np.cos(a), np.zeros(len(x)), LAT0, LON0, 0.0
    )
    v = rate * np.arctan(x / depth) / np.pi
    return pd.DataFrame({
        "station": [f"S{i:03d}" for i in range(len(x))], "lon": lon, "lat": lat,
        "ve_mm_yr": plate[0] - v * np.cos(a), "vn_mm_yr": plate[1] + v * np.sin(a),
        "sig_ve": 1.0, "sig_vn": 1.0, "withheld": "",
    })  # fmt: skip


def run(tmp_path, df, **over):
    v, s = tmp_path / "velocities.csv", tmp_path / "settings.json"
    v.write_text("# relative to REF0\n" + df.to_csv(index=False))
    s.write_text(json.dumps(SETTINGS | over))
    return ir.run_files(v, s, tmp_path / "out")


def test_a_fault_put_in_comes_back_left_lateral_and_at_its_depth(tmp_path):
    r = run(tmp_path, field())
    locked = r["fits"]["locked"]
    assert r["state"] == ir.FITTED and not r["depth_held"]
    assert locked["rate"] == pytest.approx(30, abs=0.5) and locked["depth"] == 12
    assert locked["trend_per_100km"] == pytest.approx(0, abs=0.1)
    assert r["labels"] == ["interim, pending team review"]
    assert [s["station"] for s in r["stations"]] == [f"S{i:03d}" for i in range(14)]
    assert json.loads((tmp_path / "out" / ir.RESULT).read_text()) == r
    picks = pd.read_csv(tmp_path / "out" / ir.PICKS)
    assert picks["model"].value_counts().to_dict() == {"locked": 100, "creep": 100}


def test_the_curve_is_the_model_at_the_stations(tmp_path):
    r = run(tmp_path, field())
    c = r["curve"]
    for m in ("none", "creep", "locked"):
        for s in r["stations"]:
            at = np.interp(s["x_km"], c["x_km"], c[m])
            assert at + s["residual"][m] == pytest.approx(s["v"], abs=0.1)


def test_a_withheld_station_is_not_used_and_is_named(tmp_path):
    df = field()
    df.loc[3, "withheld"] = "final segment only 0.4 yr"
    df.loc[14] = ["AWAY", LON0, LAT0 + 3, 0, 0, 1, 1, "too short"]  # not on this profile
    r = run(tmp_path, df)
    assert r["withheld"] == [{"station": "S003", "reason": "final segment only 0.4 yr"}]
    assert "S003" not in [s["station"] for s in r["stations"]]


def test_what_the_field_warns_about_is_kept_with_the_result(tmp_path):
    header = (
        "# velocities relative to station REF0\n"
        "# left out: GONE: no segment has 3 epochs\n"
        "# warning: the CRD files use more than one geodetic datum\n"
    )
    v, s = tmp_path / "v.csv", tmp_path / "s.json"
    s.write_text(json.dumps(SETTINGS))
    notes = [
        "left out of the velocity field: GONE: no segment has 3 epochs",
        "the CRD files use more than one geodetic datum",
    ]
    for x in (X, np.linspace(5, 100, 12)):  # fitted, and not resolvable
        v.write_text(header + field(x).to_csv(index=False))
        assert ir.run_files(v, s, tmp_path / "out")["field_notes"] == notes
    assert run(tmp_path, field())["field_notes"] == []


def test_a_station_named_NULL_is_a_station(tmp_path):
    df = field()
    df.loc[3, "station"] = "NULL"
    assert "NULL" in [s["station"] for s in run(tmp_path, df)["stations"]]


def test_a_station_on_the_far_side_of_the_earth_is_on_no_profile():
    df = field()
    df.loc[0, ["lon", "lat"]] = [LON0 - 180, -LAT0]  # folds back onto the origin
    assert "S000" not in set(ir.on_plane(df, (LON0, LAT0))["sites"])


def test_stations_that_resolve_nothing_get_no_fit(tmp_path):
    r = run(tmp_path, field(np.linspace(5, 100, 12)))
    assert r["state"] == ir.NOT_RESOLVABLE and "one side of the fault" in r["why"]
    assert "fits" not in r and len(r["stations"]) == 12 and len(r["coverage"]) == 3
    assert not (tmp_path / "out" / ir.PICKS).exists()


def test_the_preview_agrees_with_the_run(tmp_path):
    r = run(tmp_path, field())
    p = ir.preview(field(), field()[:0], ir.RunSettings.from_dict(SETTINGS))
    assert [c["tier"] for c in p["coverage"]] == [c["tier"] for c in r["coverage"]]
    assert [s["station"] for s in p["stations"]] == [s["station"] for s in r["stations"]]


@pytest.mark.parametrize(
    "over",
    [
        {"azimuth_deg": "55"}, {"azimuth_deg": float("nan")}, {"halfwidth_km": 0},
        {"origin_lonlat": [124.6]}, {"origin_lonlat": [1240.6, 11.1]}, {"x0_km": True},
        {"literature_depth_km": [5, 10, 25]}, {"n_samples": 10**7}, {"seed": 1.5}, {"path": "/etc"},
    ],
)  # fmt: skip
def test_bad_settings_are_refused(over):
    with pytest.raises(ValueError):
        ir.RunSettings.from_dict(SETTINGS | over)


def test_a_missing_setting_is_named():
    with pytest.raises(ValueError, match="missing settings: azimuth_deg"):
        ir.RunSettings.from_dict({k: v for k, v in SETTINGS.items() if k != "azimuth_deg"})


def test_the_command_line(tmp_path):
    v, s = tmp_path / "v.csv", tmp_path / "s.json"
    v.write_text(field().to_csv(index=False))
    s.write_text(json.dumps(SETTINGS))
    args = ["interseismic", str(v), "--settings", str(s), "--out", str(tmp_path / "out")]
    done = CliRunner().invoke(group, args)
    assert done.exit_code == 0 and "fitted 14 stations" in done.output
    v.write_text("station,lon\nA,1\n")
    done = CliRunner().invoke(group, args)
    assert done.exit_code == 1 and "no column lat" in done.output
