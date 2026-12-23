"""
Interim interseismic fit on a velocity profile: grid search, regional trend, bootstrap.

STATUS: INTERIM, pending the team's review (docs/SETTLED.md section 3, 2026-12-23).
Every result carries that label. `profile2d` stays the port of the MATLAB that
produced the published numbers; this module is the model the console offers, and it
follows docs/project_documentation/fault_model_priors.md instead of the scripts.

THE MODEL
---------
Profile-normal velocity at distance x along the profile:

    v(x) = offset + trend * x + rate * shape(x)

    locked   shape = atan((x - x0) / D) / pi         locked to depth D (Savage & Burford)
    creep    shape = -1/2 or +1/2, stepping at x0    slipping to the surface
    none     no fault

`rate` is the far-field velocity difference across the fault, in mm/yr. Positive is
left-lateral: facing along the profile, the far side moves to the left. The fault is
vertical and infinitely long, and slips at the full rate below D. Dip is not a
parameter, because surface velocities can't separate it from x0: for a dipping fault
x0 is where the bottom edge of the locked part sits.

THE TREND IS ON BY DEFAULT
--------------------------
`trend` stands for strain the profile's fault doesn't cause: neighbouring faults,
block rotation. A single-fault fit without it puts that strain into the rate, and
tests/test_interseismic.py shows it overstating a known rate. Without the trend a
result is labelled single-segment and exploratory.

A straight line only stands for strain spread across the whole profile. A second
fault within about 100 km bends the profile, and then either fit can be wrong by tens
of percent, in either direction. So every run also fits the locked model the other
way, and warns when the two rates differ by more than a fifth.

It has a cost. A deeply locked fault is nearly a straight line across a short
profile, so rate, depth and trend trade off. A trend free to take any value leaves
almost no station layout able to resolve a depth. So the trend is held within
TREND_LIMIT, the size regional strain plausibly has, and a fit that reaches the limit
says so. `trend_limit=None` leaves it free.

WHAT IS FITTED DEPENDS ON THE STATIONS
--------------------------------------
`run_gated` first asks what this layout could resolve (`coverage`): the expected
errors of rate and depth for a 20 mm/yr fault locked to 20 km. Rate and depth: both
are fitted. Rate only: the depth is held at the literature value and the rate is
fitted. Neither: nothing is fitted. The test doesn't look at the velocities, so it
can't be passed by leaving out a station that fits badly. It says nothing about a
fault locked to only a few km.

HOW IT IS SOLVED
----------------
offset, trend and rate are linear, so they are solved exactly for each (x0, D) of
the grid. The best model is the one with the smallest chi-square, never the one whose
reduced chi-square is closest to 1. Errors are propagated with the profile azimuth
and have a floor. Uncertainty is a bootstrap over stations.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import numpy as np
import pandas as pd

from .profile2d import Profile, ProfileData, project

Model = Literal["none", "creep", "locked"]
MODELS: tuple[Model, ...] = ("none", "creep", "locked")

INTERIM = "interim, pending team review"
EXPLORATORY = "single-segment, exploratory: fitted without a regional trend"
SIGMA_FLOOR = 0.5  # mm/yr (fault_model_priors.md, after Lindsey & Fialko 2013)
# The team's interim choice (2026-12-23): a locking depth search covers at least this.
DEPTH_MUST_COVER = (10.0, 35.0)
TREND_LIMIT = 0.02  # mm/yr per km: 2 mm/yr per 100 km, either way
TREND_RATE_CHANGE = 0.2  # rates differing by more, with and without the trend, are flagged
MIN_DOF = 2
# The coverage test: a fault of this rate, locked to these depths. The first decides.
COVERAGE_RATE = 20.0
COVERAGE_DEPTHS = (20.0, 15.0, 28.0)
COVERAGE_REACH = 6.0  # locking depths: stations farther than this add almost nothing
COVERAGE_SIGMA = 1.0  # mm/yr: formal velocity errors understate the real ones
RATE_AND_DEPTH, RATE_ONLY, NEITHER = "rate-and-depth", "rate-only", "neither"
COVERAGE_LIMITS = {"rate": 6.0, "rate_with_depth": 4.0, "depth": 7.0}  # 1-sigma, mm/yr and km
# The fit's own floor. Locked, with an offset, a trend and a searched position: 5 free
# parameters when the depth is searched too, 4 when it is held.
MIN_STATIONS = {RATE_AND_DEPTH: 5 + MIN_DOF, RATE_ONLY: 4 + MIN_DOF}
DEPTH_WIDE_KM = 4 * COVERAGE_LIMITS["depth"]  # a 95% range wider than this resolves no depth
DEPTH_AXIS = np.arange(1.0, 41.0)  # km, for the misfit against depth
# A grid node whose linear terms can't be told apart (scaled determinant) is no model.
_SINGULAR = 1e-9
_CHUNK = 64


@dataclass(frozen=True)
class Search:
    """The two non-linear axes, in km."""

    x0: np.ndarray  # the fault's position along the profile, from the origin
    depth: np.ndarray  # locking depth

    def __post_init__(self) -> None:
        for name in ("x0", "depth"):
            a = np.asarray(getattr(self, name), float)
            if a.ndim != 1 or len(a) == 0 or not np.isfinite(a).all():
                raise ValueError(f"{name} needs a list of finite values")
            if len(a) > 1 and not (np.diff(a) > 0).all():
                raise ValueError(f"{name} must increase")
            object.__setattr__(self, name, a)
        if self.depth[0] <= 0:
            raise ValueError(
                "locking depths must be above 0; a fault locked to 0 km is the creep model"
            )

    def covers_depths(self) -> bool:
        lo, hi = DEPTH_MUST_COVER
        return bool(self.depth[0] <= lo and self.depth[-1] >= hi)


@dataclass(frozen=True)
class Fit:
    """One model fitted to one profile."""

    model: Model
    trend_fitted: bool
    offset: float  # mm/yr at x = 0
    trend: float  # mm/yr per km
    rate: float | None  # mm/yr, positive left-lateral
    x0: float | None  # km
    depth: float | None  # km
    chi2: float
    n: int
    n_parameters: int  # the linear terms, and each searched axis with more than one value
    residuals: np.ndarray  # mm/yr, observed minus modelled
    at_edge: tuple[str, ...]  # searched axes whose best values reach the first or last
    trend_at_limit: bool = False  # the stations ask for a steeper trend than allowed

    @property
    def dof(self) -> int:
        return self.n - self.n_parameters

    @property
    def reduced_chi2(self) -> float:
        return self.chi2 / self.dof

    def predict(self, x_km: np.ndarray) -> np.ndarray:
        x = np.asarray(x_km, float)
        v = self.offset + self.trend * x
        if self.model != "none":
            v = (
                v
                + self.rate
                * _shape(self.model, x, np.array([self.x0]), np.array([self.depth or 1.0]))[0]
            )
        return v


def prepare(
    df: pd.DataFrame, profile: Profile, *, reference: str | None, sigma_floor: float = SIGMA_FLOOR
) -> ProfileData:
    """Velocities on the profile, errors propagated and floored, reference removed.

    The reference station's velocity is zero by definition, not a measurement. The
    offset term takes up whatever it really does. It may lie outside the profile's
    band; a name that isn't in the table is refused.
    """
    if not (math.isfinite(sigma_floor) and sigma_floor > 0):
        raise ValueError("the error floor must be above 0")
    if reference:
        is_reference = df["sites"].astype(str).str.strip() == reference.strip()
        if not is_reference.any():
            raise ValueError(f"the reference {reference} is not in the velocity table")
        df = df[~is_reference]
    # Before projecting: a station without a position is in no band, so it would just vanish.
    if not np.isfinite(df[["Ecoord", "Ncoord"]].to_numpy(float)).all():
        raise ValueError("the velocity table has a missing or non-numeric coordinate")
    data = project(df, profile, sigma="propagated")
    if not (
        np.isfinite(data.v_orth).all()
        and np.isfinite(data.err).all()
        and np.isfinite(data.x_km).all()
    ):
        raise ValueError("the velocity table has a missing or non-numeric value")
    sites = np.char.strip(data.sites.astype(str))
    names, counts = np.unique(sites, return_counts=True)
    if (counts > 1).any():
        raise ValueError(f"stations listed more than once: {', '.join(names[counts > 1])}")
    # The floor would turn "no error given" into a precise measurement.
    if (data.err <= 0).any():
        raise ValueError(
            f"stations with no velocity error: {', '.join(sites[data.err <= 0])}. "
            "If one is the reference station, name it as the reference"
        )
    return ProfileData(sites, data.x_km, data.v_orth, np.maximum(data.err, sigma_floor))


def _nodes(model: Model, search: Search) -> tuple[np.ndarray, np.ndarray]:
    """(x0, depth) of every grid node of `model`; depth is NaN where it has none."""
    if model == "none":
        return np.array([np.nan]), np.array([np.nan])
    if model == "creep":
        return search.x0, np.full(len(search.x0), np.nan)
    a, b = np.meshgrid(search.x0, search.depth, indexing="ij")
    return a.ravel(), b.ravel()


def _shape(model: Model, x: np.ndarray, x0: np.ndarray, depth: np.ndarray) -> np.ndarray:
    """The fault's velocity for a unit rate, shape (nodes, stations)."""
    dx = x[None, :] - x0[:, None]
    if model == "creep":
        return np.where(dx >= 0, 0.5, -0.5)
    return np.asarray(np.arctan(dx / depth[:, None]) / np.pi)


def _design(model: Model, x: np.ndarray, search: Search, trend: bool) -> np.ndarray:
    """Columns offset, [trend], [rate], shape (nodes, stations, terms)."""
    x0, depth = _nodes(model, search)
    cols = [np.ones((len(x0), len(x)))]
    if trend:
        cols.append(np.broadcast_to(x, (len(x0), len(x))))
    if model != "none":
        cols.append(_shape(model, x, x0, depth))
    return np.stack(cols, axis=-1)


def _solve(
    A: np.ndarray, d: np.ndarray, w: np.ndarray, limit: float | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Weighted least squares at every node for a batch of data sets.

    A (nodes, stations, terms); d and w (batch, stations). Returns the terms
    (batch, nodes, terms) and chi-square (batch, nodes), infinite where the terms
    can't be told apart, as when every station is on one side of a creeping fault.

    With `limit` the second term, the trend, stays within +/- limit. Chi-square is a
    bowl, so where the free trend is outside, the best allowed one is the nearer end.
    """
    N = np.einsum("bs,ksp,ksq->bkpq", w, A, A, optimize=True)
    y = np.einsum("bs,ksp->bkp", w * d, A, optimize=True)
    scale = np.sqrt(np.einsum("bkpp->bkp", N))
    scale = np.where(scale > 0, scale, 1.0)
    M = N / (scale[..., :, None] * scale[..., None, :])
    ok = np.linalg.det(M) > _SINGULAR
    M = np.where(ok[..., None, None], M, np.eye(M.shape[-1]))
    m = np.linalg.solve(M, (y / scale)[..., None])[..., 0] / scale
    dd = np.einsum("bs,bs,bs->b", w, d, d)[:, None]
    chi2 = dd - np.einsum("bkp,bkp->bk", m, y)
    if limit is not None and (over := np.abs(m[..., 1]) > limit).any():
        rest = [i for i in range(m.shape[-1]) if i != 1]
        t = np.clip(m[..., 1], -limit, limit)
        held = np.empty_like(m)
        held[..., 1] = t
        right = (y[..., rest] - N[..., rest, 1] * t[..., None]) / scale[..., rest]
        held[..., rest] = (
            np.linalg.solve(M[..., rest, :][..., rest], right[..., None])[..., 0] / scale[..., rest]
        )
        misfit = (
            dd
            - 2 * np.einsum("bkp,bkp->bk", held, y)
            + np.einsum("bkp,bkpq,bkq->bk", held, N, held, optimize=True)
        )
        m = np.where(over[..., None], held, m)
        chi2 = np.where(over, misfit, chi2)
    return m, np.where(ok, np.maximum(chi2, 0.0), np.inf)


def _tied(chi2: np.ndarray) -> np.ndarray:
    """Which nodes fit as well as the best one, for each row of (batch, nodes)."""
    low = chi2.min(axis=1, keepdims=True)
    return np.asarray(chi2 <= low + 1e-9 * (1.0 + low))


def _best(chi2: np.ndarray, rng: np.random.Generator | None = None) -> np.ndarray:
    """The grid node with the smallest chi-square, for each row of (batch, nodes).

    A creeping fault fits equally well anywhere between two neighbouring stations, so
    nodes tie. Taking the first would always report the low end, and give resamples
    that agree on it a falsely narrow interval. With `rng` a tied node is drawn at
    random, so the resamples spread over the gap; without it the middle one is taken.
    """
    tied = _tied(chi2)
    count = tied.sum(axis=1)
    nth = (count - 1) // 2 if rng is None else rng.integers(count)
    return np.asarray(np.argmax(np.cumsum(tied, axis=1) > nth[:, None], axis=1))


def _n_parameters(model: Model, search: Search, trend: bool) -> int:
    n = 1 + int(trend)
    if model != "none":
        n += 1 + int(len(search.x0) > 1)
    if model == "locked":
        n += int(len(search.depth) > 1)
    return n


def fit(
    data: ProfileData, model: Model, search: Search, *, trend: bool = True,
    trend_limit: float | None = TREND_LIMIT,
) -> Fit:  # fmt: skip
    """The minimum chi-square model of the grid."""
    if model not in MODELS:
        raise ValueError(f"model must be one of {', '.join(MODELS)}, not {model!r}")
    p = _n_parameters(model, search, trend)
    if len(data) - p < MIN_DOF:
        raise ValueError(
            f"{len(data)} stations are too few for the {model} model: it has {p} free "
            f"parameters and needs at least {p + MIN_DOF} stations"
        )
    A = _design(model, data.x_km, search, trend)
    m, chi2 = _solve(
        A, data.v_orth[None], 1.0 / data.err[None] ** 2, trend_limit if trend else None
    )
    if not np.isfinite(chi2).any():
        raise ValueError(
            f"these stations can't constrain the {model} model: none of them lies across the fault"
        )
    k = int(_best(chi2)[0])
    terms = m[0, k]
    x0, depth = (a[k] for a in _nodes(model, search))
    residuals = data.v_orth - A[k] @ terms
    at_edge = _edges(model, search, x0, depth)
    if model == "creep" and len(search.x0) > 1 and _tied(chi2)[0, [0, -1]].any():
        at_edge = ("x0",)  # the positions that fit equally well reach an end of the search
    return Fit(
        model=model, trend_fitted=trend, offset=float(terms[0]), trend=float(terms[1]) if trend else 0.0,
        rate=None if model == "none" else float(terms[-1]),
        x0=None if model == "none" else float(x0),
        depth=float(depth) if model == "locked" else None,
        # From the residuals: the expanded form loses digits when the fit is close.
        chi2=float(np.sum((residuals / data.err) ** 2)), n=len(data), n_parameters=p,
        residuals=residuals, at_edge=at_edge,
        trend_at_limit=bool(trend and trend_limit is not None
        and abs(terms[1]) >= trend_limit * (1 - 1e-9)),
    )  # fmt: skip


def _edges(model: Model, search: Search, x0: float, depth: float) -> tuple[str, ...]:
    out = []
    if model != "none" and len(search.x0) > 1 and x0 in (search.x0[0], search.x0[-1]):
        out.append("x0")
    if model == "locked" and len(search.depth) > 1 and depth in (search.depth[0], search.depth[-1]):
        out.append("depth")
    return tuple(out)


@dataclass
class Bootstrap:
    """One model refitted to resampled stations."""

    picks: pd.DataFrame  # one row per resample: rate, depth, x0, offset, trend
    redrawn: int  # draws set aside because they couldn't constrain the model
    edge_fraction: dict[str, float]  # share of picks at an end of each searched axis
    seed: int

    def intervals(self, level: float = 0.95) -> pd.DataFrame:
        a = (1 - level) / 2
        q = self.picks.quantile([a, 0.5, 1 - a]).T
        q.columns = ["low", "median", "high"]
        return q


def bootstrap(
    data: ProfileData, search: Search, *, trend: bool = True, model: Model = "locked",
    n_samples: int = 1000, seed: int = 0, trend_limit: float | None = TREND_LIMIT,
) -> Bootstrap:  # fmt: skip
    """Resample the stations with replacement and refit, `n_samples` times.

    A draw with too few different stations, or with none across the fault, is drawn
    again and counted: the count says how much the answer hangs on a few stations.
    """
    if model == "none":
        raise ValueError("the bootstrap needs a model with a fault")
    if n_samples < 1:
        raise ValueError("n_samples must be at least 1")
    fit(
        data, model, search, trend=trend, trend_limit=trend_limit
    )  # refuses what can't be fitted at all
    n, p = len(data), _n_parameters(model, search, trend)
    A = _design(model, data.x_km, search, trend)
    x0, depth = _nodes(model, search)
    w0 = 1.0 / data.err**2
    rng = np.random.default_rng(seed)
    rows: list[np.ndarray] = []
    redrawn = have = 0
    while have < n_samples:
        counts = rng.multinomial(n, np.full(n, 1.0 / n), size=min(_CHUNK, n_samples - have))
        enough = (counts > 0).sum(1) > p
        redrawn += int((~enough).sum())
        counts = counts[enough]
        if len(counts):
            m, chi2 = _solve(
                A, np.broadcast_to(data.v_orth, counts.shape), counts * w0,
                trend_limit if trend else None,
            )  # fmt: skip
            good = np.isfinite(chi2).any(1)
            redrawn += int((~good).sum())
            m, chi2 = m[good], chi2[good]
            k = _best(chi2, rng if model == "creep" else None)
            t = m[np.arange(len(k)), k]
            slope = t[:, 1] if trend else np.zeros(len(k))
            rows.append(np.column_stack([t[:, -1], depth[k], x0[k], t[:, 0], slope]))
            have += len(k)
        if redrawn > 20 * n_samples + 1000:
            raise ValueError("almost no resample of these stations can constrain the model")
    picks = pd.DataFrame(np.vstack(rows), columns=["rate", "depth", "x0", "offset", "trend"])
    if model == "creep":
        picks = picks.drop(columns="depth")
    if not trend:
        picks = picks.drop(columns="trend")
    axes = {"x0": search.x0} | ({"depth": search.depth} if model == "locked" else {})
    edge = {k: float(picks[k].isin([a[0], a[-1]]).mean()) for k, a in axes.items() if len(a) > 1}
    return Bootstrap(picks, redrawn, edge, seed)


def recovery(
    data: ProfileData, truth: Fit, search: Search, *, n_samples: int = 200, seed: int = 0,
    trend_limit: float | None = TREND_LIMIT,
) -> pd.DataFrame:  # fmt: skip
    """Would these stations find this model? Simulate it with their errors and refit.

    Rows rate, depth and x0 (whichever the model has); columns truth, low, median and
    high of the refitted values (95%). A parameter whose range fills its search was
    not constrained by this station layout.
    """
    if truth.model == "none":
        raise ValueError("a recovery test needs a model with a fault")
    rng = np.random.default_rng(seed)
    clean = truth.predict(data.x_km)
    d = clean + rng.standard_normal((n_samples, len(data))) * data.err
    A = _design(truth.model, data.x_km, search, truth.trend_fitted)
    x0, depth = _nodes(truth.model, search)
    out: list[np.ndarray] = []
    for i in range(0, n_samples, _CHUNK):
        b = d[i : i + _CHUNK]
        m, chi2 = _solve(
            A, b, np.broadcast_to(1.0 / data.err**2, b.shape),
            trend_limit if truth.trend_fitted else None,
        )  # fmt: skip
        k = _best(chi2, rng if truth.model == "creep" else None)
        out.append(np.column_stack([m[np.arange(len(k)), k, -1], depth[k], x0[k]]))
    q = np.quantile(np.vstack(out), [0.025, 0.5, 0.975], axis=0)
    table = pd.DataFrame(
        {"truth": [truth.rate, truth.depth, truth.x0], "low": q[0], "median": q[1], "high": q[2]},
        index=["rate", "depth", "x0"], dtype=float,
    )  # fmt: skip
    return table.drop(index="depth") if truth.model == "creep" else table


@dataclass(frozen=True)
class Coverage:
    """What a station layout could resolve about a fault locked to `depth`."""

    depth: float  # km
    tier: str  # RATE_AND_DEPTH, RATE_ONLY or NEITHER
    sigma_rate: float | None  # mm/yr, 1-sigma; None where it can't be worked out
    sigma_depth: float | None  # km
    n_left: int  # stations within reach, on each side of the trace
    n_right: int


def coverage(data: ProfileData, depth: float = COVERAGE_DEPTHS[0]) -> Coverage:
    """Expected errors of rate and locking depth from where the stations are.

    Linearised about COVERAGE_RATE at the trace (x = 0), with an offset. Uses the
    stations' positions and errors, never their velocities. A layout with fewer
    stations than a fit needs (MIN_STATIONS) is not given that tier.
    """
    near = np.abs(data.x_km) <= COVERAGE_REACH * depth
    x, err = data.x_km[near], np.maximum(data.err[near], COVERAGE_SIGMA)
    left, right = int((x < 0).sum()), int((x >= 0).sum())
    G = np.column_stack([
        np.arctan(x / depth) / np.pi,
        -COVERAGE_RATE / np.pi * x / (depth**2 + x**2),
        np.ones(len(x)),
    ]) / err[:, None]  # fmt: skip
    if not left or not right:
        return Coverage(depth, NEITHER, None, None, left, right)

    def sigmas(columns: list[int]) -> np.ndarray | None:
        F = G[:, columns].T @ G[:, columns]
        scale = np.sqrt(np.diag(F))
        if (scale == 0).any():
            return None
        F = F / np.outer(scale, scale)
        if np.linalg.det(F) <= _SINGULAR:
            return None
        return np.asarray(np.sqrt(np.diag(np.linalg.inv(F))) / scale)

    # Both tiers judge the rate with the depth unknown, so a rate-only layout is one
    # whose rate survives not knowing the depth.
    s = sigmas([0, 1, 2])
    if s is None:
        return Coverage(depth, NEITHER, None, None, left, right)
    rate, deep = float(s[0]), float(s[1])
    lim = COVERAGE_LIMITS
    n = len(data)  # all of them: the fit uses the ones out of reach too
    if (
        rate <= lim["rate_with_depth"]
        and deep <= lim["depth"]
        and n >= MIN_STATIONS[RATE_AND_DEPTH]
    ):
        tier = RATE_AND_DEPTH
    else:
        tier = RATE_ONLY if rate <= lim["rate"] and n >= MIN_STATIONS[RATE_ONLY] else NEITHER
    return Coverage(depth, tier, rate, deep, left, right)


def misfit_by_depth(
    data: ProfileData, search: Search, *, trend_limit: float | None = TREND_LIMIT,
    depths: np.ndarray = DEPTH_AXIS,
) -> pd.DataFrame:  # fmt: skip
    """The best locked fault at each depth, with the regional trend and without.

    Columns depth, then chi2, rate and x0 with the trend, and the same without it
    (`_no_trend`; NaN where there are too few stations). A flat curve is a depth these
    velocities can't tell.
    """
    rows = []
    for d in depths:
        at = Search(search.x0, np.array([d]))
        row: dict[str, float | None] = {"depth": float(d)}
        for trend, tail in ((True, ""), (False, "_no_trend")):
            try:
                f = fit(data, "locked", at, trend=trend, trend_limit=trend_limit)
                row |= {f"chi2{tail}": f.chi2, f"rate{tail}": f.rate, f"x0{tail}": f.x0}
            except ValueError:
                row |= dict.fromkeys((f"chi2{tail}", f"rate{tail}", f"x0{tail}"), math.nan)
        rows.append(row)
    return pd.DataFrame(rows)


@dataclass
class Result:
    """What one run found, with everything needed to judge and repeat it."""

    data: ProfileData
    fits: dict[Model, Fit]
    other_trend: (
        Fit | None
    )  # the locked model with the trend term switched; None if too few stations
    bootstrap: Bootstrap
    recovery: pd.DataFrame
    labels: list[str]
    warnings: list[str]
    settings: dict[str, Any] = field(default_factory=dict)
    # The creep model's own uncertainty: `bootstrap` and `recovery` are the locked model's.
    creep_bootstrap: Bootstrap | None = None
    misfit: pd.DataFrame | None = None  # misfit_by_depth
    coverage: list[Coverage] = field(default_factory=list)
    # The locked model at the ends of the literature range, when the depth was held.
    depth_ends: list[Fit] = field(default_factory=list)


def run(
    df: pd.DataFrame, profile: Profile, search: Search, *, reference: str | None = None,
    trend: bool = True, trend_limit: float | None = TREND_LIMIT,
    sigma_floor: float = SIGMA_FLOOR, reach_km: float | None = None,
    n_samples: int = 1000, seed: int = 0,
) -> Result:  # fmt: skip
    """Fit no fault, a creeping one and a locked one, and say how far to trust the last."""
    data = within(prepare(df, profile, reference=reference, sigma_floor=sigma_floor), reach_km)
    fits = {m: fit(data, m, search, trend=trend, trend_limit=trend_limit) for m in MODELS}
    try:
        other = fit(data, "locked", search, trend=not trend, trend_limit=trend_limit)
    except ValueError:  # one station too few for the extra term
        other = None
    how: dict[str, Any] = {"trend": trend, "n_samples": n_samples, "seed": seed}
    boot = bootstrap(data, search, trend_limit=trend_limit, **how)
    creep_boot = bootstrap(data, search, model="creep", trend_limit=trend_limit, **how)
    recovered = recovery(data, fits["locked"], search, seed=seed, trend_limit=trend_limit)
    labels = [INTERIM] + ([] if trend else [EXPLORATORY])
    settings = {
        "profile": asdict(profile), "x0": search.x0.tolist(), "depth": search.depth.tolist(),
        "reference": reference, "trend": trend, "trend_limit": trend_limit,
        "sigma_floor": sigma_floor, "reach_km": reach_km,
        "n_samples": n_samples, "seed": seed,
        "velocities_sha256": hashlib.sha256(df.to_csv(index=False).encode()).hexdigest(),
    }  # fmt: skip
    warnings = _warnings(data, fits, other, boot, search)
    return Result(
        data, fits, other, boot, recovered, labels, warnings, settings, creep_boot,
        misfit_by_depth(data, search, trend_limit=trend_limit),
        [coverage(data, d) for d in COVERAGE_DEPTHS],
    )  # fmt: skip


def within(data: ProfileData, reach_km: float | None) -> ProfileData:
    """The stations no farther than `reach_km` along the profile, either way."""
    if reach_km is None:
        return data
    if not (math.isfinite(reach_km) and reach_km > 0):
        raise ValueError("the profile's length must be above 0")
    return data.take(np.flatnonzero(np.abs(data.x_km) <= reach_km))


class NotResolvableError(ValueError):
    """These stations could resolve neither rate nor depth, so nothing was fitted."""

    def __init__(self, coverage: list[Coverage]) -> None:
        self.coverage = coverage
        c = coverage[0]
        why = (
            "every station is on one side of the fault"
            if not (c.n_left and c.n_right)
            else "too few stations, or none in the right places"
            if c.sigma_rate is None or c.sigma_rate <= COVERAGE_LIMITS["rate"]
            else f"the rate would be uncertain by {c.sigma_rate:.0f} mm/yr"
        )
        super().__init__(
            f"these stations can't resolve a rate on a fault locked to {c.depth:g} km: {why}"
        )


def run_gated(
    df: pd.DataFrame, profile: Profile, search: Search, *,
    literature_depth: tuple[float, float, float], reach_km: float | None = None,
    sigma_floor: float = SIGMA_FLOOR, **kw: Any,
) -> Result:  # fmt: skip
    """`run`, fitting only what the stations could resolve.

    `literature_depth` is (default, low, high) in km. It is used when the coverage
    test allows a rate but no depth: the depth is held there, and the rate is also
    given at both ends of the range. Raises NotResolvableError when it allows neither.
    """
    default, low, high = literature_depth
    if not 0 <= low <= default <= high:
        raise ValueError("the literature depth must lie inside its range")
    data = within(
        prepare(df, profile, reference=kw.get("reference"), sigma_floor=sigma_floor), reach_km
    )
    found = [coverage(data, d) for d in COVERAGE_DEPTHS]
    if found[0].tier == NEITHER:
        raise NotResolvableError(found)
    held = found[0].tier == RATE_ONLY
    if held:
        # A fault locked to 0 km is the creep model, which is fitted anyway.
        search = Search(search.x0, np.array([max(default, DEPTH_AXIS[0])]))
    result = run(df, profile, search, reach_km=reach_km, sigma_floor=sigma_floor, **kw)
    if held:
        how = {k: kw[k] for k in ("trend", "trend_limit") if k in kw}
        result.depth_ends = [
            fit(data, "locked", Search(search.x0, np.array([d])), **how)
            for d in dict.fromkeys(float(max(v, DEPTH_AXIS[0])) for v in (low, high))
        ]
    result.settings["literature_depth"] = [default, low, high]
    return result


def _warnings(
    data: ProfileData,
    fits: dict[Model, Fit],
    other_trend: Fit | None,
    boot: Bootstrap,
    search: Search,
) -> list[str]:
    out = []
    locked = fits["locked"]
    # Misfits in units of the locked model's own scatter, when that is above 1.
    scale = max(1.0, locked.reduced_chi2)
    for other, text in (
        ("none", "a profile with no fault"),
        ("creep", "a fault creeping to the surface"),
    ):
        gain = (fits[other].chi2 - locked.chi2) / scale  # type: ignore[index]
        if gain <= -4.0:
            out.append(f"Use another model: {text} fits better than a locked one.")
            if fits[other].at_edge:  # type: ignore[index]
                out.append(
                    f"The best positions of the creeping fault, around {fits[other].x0:g} km, "  # type: ignore[index]
                    "reach the end of its search range."
                )
        elif gain < 4.0:
            out.append(
                f"The locked fault fits no better than {text}, so its depth and rate aren't resolved."
            )
    if other_trend is None:
        out.append("Too few stations to compare the fit with and without a regional trend.")
    else:
        a, b = (locked, other_trend) if locked.trend_fitted else (other_trend, locked)
        assert a.rate is not None and b.rate is not None
        if abs(a.rate - b.rate) > TREND_RATE_CHANGE * max(abs(a.rate), abs(b.rate)):
            out.append(f"The rate depends on the regional trend: {a.rate:.1f} mm/yr with it, "
                       f"{b.rate:.1f} without. Check for another fault near the profile.")  # fmt: skip
    if locked.trend_at_limit:
        out.append("The regional trend is at its limit: the stations ask for a steeper one. "
                   "Another fault or a block rotation may be moving them.")  # fmt: skip
    if locked.reduced_chi2 > 3:
        out.append(f"The model fits poorly: reduced chi-square is {locked.reduced_chi2:.1f}. "
                   "Something else moves these stations, or their errors are too small.")  # fmt: skip
    names = {"depth": "locking depth", "x0": "fault position"}
    for axis in locked.at_edge:
        value = getattr(locked, axis)
        out.append(f"The best {names[axis]}, {value:g} km, is at the end of its search range.")
    for axis, share in boot.edge_fraction.items():
        if share > 0.1 and axis not in locked.at_edge:
            out.append(
                f"{share:.0%} of the resamples put the {names[axis]} at an end of its search range."
            )
    if len(search.depth) > 1:
        low, high = boot.intervals().loc["depth", ["low", "high"]]
        if high - low > DEPTH_WIDE_KM:
            out.append(f"The depth is not resolved: its 95% range is {low:g} to {high:g} km.")
    if len(search.depth) > 1 and not search.covers_depths():
        out.append("The locking depth search doesn't cover 10 to 35 km.")
    if locked.rate is not None and locked.rate < 0:
        out.append("The best rate is right-lateral; the Philippine Fault is left-lateral.")
    near, far = np.abs(data.x_km - (locked.x0 or 0.0)), np.abs(data.x_km - (locked.x0 or 0.0)).max()
    if far < 50:
        out.append(f"No station is more than 50 km from the fault (the farthest is at {far:.0f} km), "
                   "so rate and depth trade off.")  # fmt: skip
    if locked.depth != search.depth[0] and not (near < (locked.depth or 0.0) / 2).any():
        out.append(
            "No station is within half the locking depth of the fault, so the depth is poorly constrained."
        )
    if min((data.x_km < (locked.x0 or 0.0)).sum(), (data.x_km >= (locked.x0 or 0.0)).sum()) < 2:
        out.append("Fewer than two stations are on one side of the fault.")
    if boot.redrawn > 0.1 * len(boot.picks):
        out.append(f"{boot.redrawn} resamples couldn't constrain the model and were drawn again: "
                   "the result depends on a few stations.")  # fmt: skip
    return out
