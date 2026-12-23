"""One interim profile fit, from files to files: what the console's worker runs.

    pogf-modeling interseismic velocities.csv --settings settings.json --out FOLDER

`velocities.csv` is the console's velocity field export (Time series page, "CSV
table"): one row per station with its longitude, latitude, east and north velocity and
their errors, all relative to one reference station. A row with a reason in `withheld`
is not a velocity yet (too short, or ended early) and is not used.

`settings.json` holds the choices, and nothing is taken from anywhere else:

    {"azimuth_deg": 55, "origin_lonlat": [124.6, 11.1], "halfwidth_km": 30,
     "reach_km": 150, "x0_km": 3, "literature_depth_km": [1, 0, 3],
     "n_samples": 1000, "seed": 1}

`origin_lonlat` is where the profile crosses the mapped fault, `azimuth_deg` the
profile's direction, `x0_km` how far either side of the trace the fault may sit.

Positions are taken on a plane touching the Earth at the origin. At 200 km from it
that is wrong by about 30 m.

FOLDER receives result.json (everything a page needs, already computed) and picks.csv
(the bootstrap's resamples). When the stations can resolve neither rate nor depth,
result.json says so and holds no fit.
"""

from __future__ import annotations

import io
import json
import math
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pymap3d

from . import interseismic as model
from .cli import parse_axis
from .fault_defaults import DEPTH_SEARCH
from .profile2d import Profile, ProfileData, _on_profile

FITTED, NOT_RESOLVABLE = "fitted", "not-resolvable"
RESULT, PICKS = "result.json", "picks.csv"
_COLUMNS = ("station", "lon", "lat", "ve_mm_yr", "vn_mm_yr", "sig_ve", "sig_vn")
_FAR_DEG = 10.0  # a station farther than this from the origin is on no profile
_CURVE_POINTS = 241


@dataclass(frozen=True)
class RunSettings:
    azimuth_deg: float
    origin_lonlat: tuple[float, float]
    halfwidth_km: float
    reach_km: float
    x0_km: float
    literature_depth_km: tuple[float, float, float]  # default, low, high
    n_samples: int = 1000
    seed: int = 0

    @classmethod
    def from_dict(cls, raw: object) -> RunSettings:
        """The settings, or ValueError naming what is wrong with them."""
        if not isinstance(raw, dict):
            raise ValueError("the settings must be a JSON object")
        known = {f.name for f in fields(cls)}
        if unknown := sorted(set(raw) - known):
            raise ValueError(f"unknown settings: {', '.join(unknown)}")
        if missing := sorted(known - {"n_samples", "seed"} - set(raw)):
            raise ValueError(f"missing settings: {', '.join(missing)}")

        def number(name: str, v: object, low: float, high: float) -> float:
            if isinstance(v, bool) or not isinstance(v, int | float) or not low <= v <= high:
                raise ValueError(f"{name} must be a number from {low:g} to {high:g}, got {v!r}")
            return float(v)

        def numbers(name: str, n: int, bounds: list[tuple[float, float]]) -> tuple[float, ...]:
            v = raw[name]
            if not isinstance(v, list | tuple) or len(v) != n:
                raise ValueError(f"{name} must be a list of {n} numbers")
            return tuple(number(name, x, *b) for x, b in zip(v, bounds, strict=True))

        def whole(name: str, default: int, low: int, high: int) -> int:
            v = raw.get(name, default)
            if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
                raise ValueError(f"{name} must be a whole number from {low} to {high}, got {v!r}")
            return int(v)

        depth = numbers("literature_depth_km", 3, [(0, 60)] * 3)
        if not depth[1] <= depth[0] <= depth[2]:
            raise ValueError("literature_depth_km must be [default, low, high], in range")
        return cls(
            azimuth_deg=number("azimuth_deg", raw["azimuth_deg"], 0, 360),
            origin_lonlat=numbers("origin_lonlat", 2, [(-180, 180), (-89, 89)]),  # type: ignore[arg-type]
            halfwidth_km=number("halfwidth_km", raw["halfwidth_km"], 1, 200),
            reach_km=number("reach_km", raw["reach_km"], 20, 400),
            x0_km=number("x0_km", raw["x0_km"], 0, 20),
            literature_depth_km=depth,  # type: ignore[arg-type]
            n_samples=whole("n_samples", 1000, 100, 10_000),
            seed=whole("seed", 0, 0, 2**31 - 1),
        )

    @property
    def profile(self) -> Profile:
        return Profile(self.azimuth_deg, (0.0, 0.0), self.halfwidth_km)

    @property
    def search(self) -> model.Search:
        step = 0.5 if self.x0_km <= 5 else 1.0
        n = math.floor(self.x0_km / step + 1e-9)
        return model.Search(step * np.arange(-n, n + 1), parse_axis(DEPTH_SEARCH, "depth"))


def read_field(path: Path | io.StringIO) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The velocities of a field export, and the rows it withholds."""
    # pandas would read a station called NULL as missing: only an empty number is.
    df = pd.read_csv(
        path, comment="#", dtype={"station": str, "withheld": str},
        keep_default_na=False, na_values={c: ["", "nan"] for c in _COLUMNS[1:]},
    )  # fmt: skip
    if missing := [c for c in _COLUMNS if c not in df.columns]:
        raise ValueError(f"the velocity table has no column {', '.join(missing)}")
    why = df["withheld"] if "withheld" in df.columns else pd.Series("", index=df.index)
    return df[why == ""].reset_index(drop=True), df[why != ""].reset_index(drop=True)


def field_notes(text: str) -> list[str]:
    """What the field export's header warns about: its `warning` and `left out` lines.

    A station left out has no row, so nothing else in the table says it is missing.
    """
    notes = []
    for line in text.splitlines():
        if not line.startswith("#"):
            break
        kind, _, rest = line[1:].strip().partition(": ")
        if kind == "warning":
            notes.append(rest)
        elif kind == "left out":
            notes.append(f"left out of the velocity field: {rest}")
    return notes


def on_plane(field: pd.DataFrame, origin_lonlat: tuple[float, float]) -> pd.DataFrame:
    """The table the profile model reads: metres from the origin, speed and azimuth."""
    lon0, lat0 = origin_lonlat
    lon, lat = field["lon"].to_numpy(float), field["lat"].to_numpy(float)
    if not (np.isfinite(lon).all() and np.isfinite(lat).all()):
        raise ValueError("the velocity table has a missing or non-numeric coordinate")
    # On a touching plane the far side of the Earth folds back over the near one.
    near = np.maximum(np.abs((lon - lon0 + 180) % 360 - 180), np.abs(lat - lat0)) <= _FAR_DEG
    f = field[near]
    east, north, _ = pymap3d.geodetic2enu(lat[near], lon[near], 0.0, lat0, lon0, 0.0)
    ve, vn = f["ve_mm_yr"].to_numpy(float), f["vn_mm_yr"].to_numpy(float)
    return pd.DataFrame({
        "sites": f["station"].to_numpy(str), "Ecoord": east, "Ncoord": north,
        "height": 0.0, "velocity": np.hypot(ve, vn),
        "azimuth": np.degrees(np.arctan2(ve, vn)) % 360, "Vu": 0.0, "hgt": 0.0,
        "erreast": f["sig_ve"].to_numpy(float), "errnorth": f["sig_vn"].to_numpy(float),
    })  # fmt: skip


def _withheld(held: pd.DataFrame, s: RunSettings) -> list[dict[str, str]]:
    """The withheld stations that lie on the profile, with the reason for each."""
    if held.empty:
        return []
    plane = on_plane(held, s.origin_lonlat)
    rows, along = _on_profile(
        plane["Ecoord"].to_numpy(float), plane["Ncoord"].to_numpy(float), s.profile
    )
    why = dict(zip(held["station"], held["withheld"], strict=True))
    names = plane["sites"].to_numpy(str)
    return [
        {"station": str(names[i]), "reason": why[names[i]]}
        for i in rows
        if abs(along[i]) <= s.reach_km
    ]


def preview(field: pd.DataFrame, held: pd.DataFrame, s: RunSettings) -> dict[str, Any]:
    """The stations a run would use and what they could resolve, without fitting."""
    data = model.within(
        model.prepare(on_plane(field, s.origin_lonlat), s.profile, reference=None), s.reach_km
    )
    return {
        "stations": _stations(data),
        "withheld": _withheld(held, s),
        "coverage": [asdict(model.coverage(data, d)) for d in model.COVERAGE_DEPTHS],
    }


def run_files(velocities: Path, settings: Path, out: Path) -> dict[str, Any]:
    """Run one fit and write FOLDER's files. Returns what result.json holds."""
    s = RunSettings.from_dict(json.loads(settings.read_text(encoding="utf-8")))
    field, held = read_field(velocities)
    result: dict[str, Any] = {
        "labels": [model.INTERIM], "settings": asdict(s), "withheld": _withheld(held, s),
        "field_notes": field_notes(velocities.read_text(encoding="utf-8")),
    }  # fmt: skip
    try:
        r = model.run_gated(
            on_plane(field, s.origin_lonlat), s.profile, s.search,
            literature_depth=s.literature_depth_km, reach_km=s.reach_km,
            n_samples=s.n_samples, seed=s.seed,
        )  # fmt: skip
    except model.NotResolvableError as exc:
        result |= {"state": NOT_RESOLVABLE, "why": str(exc), **preview(field, held, s)}
    else:
        result |= {"state": FITTED, **_as_dict(r)}
        out.mkdir(parents=True, exist_ok=True)
        _picks(r).to_csv(out / PICKS, index=False, float_format="%.6g")
    result = _plain(result)
    out.mkdir(parents=True, exist_ok=True)
    (out / RESULT).write_text(json.dumps(result, indent=1, allow_nan=False) + "\n")
    return result


def _stations(data: ProfileData) -> list[dict[str, Any]]:
    return [
        {"station": str(a), "x_km": x, "v": v, "sigma": e}
        for a, x, v, e in zip(data.sites, data.x_km, data.v_orth, data.err, strict=True)
    ]


def _picks(r: model.Result) -> pd.DataFrame:
    assert r.creep_bootstrap is not None
    return pd.concat(
        [r.bootstrap.picks.assign(model="locked"), r.creep_bootstrap.picks.assign(model="creep")],
        ignore_index=True,
    )


def _fit(f: model.Fit) -> dict[str, Any]:
    return {
        "trend_fitted": f.trend_fitted, "trend_at_limit": f.trend_at_limit,
        "offset": f.offset, "trend_per_100km": f.trend * 100,
        "rate": f.rate, "x0": f.x0, "depth": f.depth,
        "chi2": f.chi2, "reduced_chi2": f.reduced_chi2, "dof": f.dof, "at_edge": list(f.at_edge),
    }  # fmt: skip


def _intervals(b: model.Bootstrap) -> dict[str, dict[str, float]]:
    return {str(k): v for k, v in b.intervals().to_dict("index").items()}


def _as_dict(r: model.Result) -> dict[str, Any]:
    d = r.data
    assert r.creep_bootstrap is not None and r.misfit is not None
    x = np.linspace(min(d.x_km.min(), 0), max(d.x_km.max(), 0), _CURVE_POINTS)
    # The trace itself, and both sides of a creeping step, so the lines are drawn right.
    steps = [f.x0 for f in r.fits.values() if f.x0 is not None]
    x = np.unique(np.concatenate([x, *([v - 1e-6, v] for v in steps)]))
    stations = _stations(d)
    for i, row in enumerate(stations):
        row["residual"] = {m: float(f.residuals[i]) for m, f in r.fits.items()}
    held = len(r.settings["depth"]) == 1
    return {
        "coverage": [asdict(c) for c in r.coverage],
        "depth_held": held,
        "trend_limit_per_100km": r.settings["trend_limit"] * 100,
        "warnings": r.warnings,
        "fits": {m: _fit(f) for m, f in r.fits.items()},
        "without_trend": _fit(r.other_trend) if r.other_trend else None,
        "depth_ends": [_fit(f) for f in r.depth_ends],
        "intervals": {
            "locked": _intervals(r.bootstrap),
            "creep": _intervals(r.creep_bootstrap),
        },
        "recovery": r.recovery.to_dict("index"),
        "misfit": r.misfit.to_dict("list"),
        "curve": {
            "x_km": x.tolist(),
            **{m: f.predict(x).tolist() for m, f in r.fits.items()},
        },
        "stations": stations,
        "velocities_sha256": r.settings["velocities_sha256"],
    }


def _plain(v: Any) -> Any:
    """JSON types only: numpy scalars unwrapped, and a number that isn't one as null."""
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_plain(x) for x in v]
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v
