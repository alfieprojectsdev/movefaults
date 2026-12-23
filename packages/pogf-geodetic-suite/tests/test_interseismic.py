"""The interim profile fit: does it find what was put in, and does it say when it can't?"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pogf_geodetic_suite.modeling import fault_defaults, interseismic
from pogf_geodetic_suite.modeling.cli import parse_axis
from pogf_geodetic_suite.modeling.interseismic import EXPLORATORY, INTERIM, Search, bootstrap, fit
from pogf_geodetic_suite.modeling.inversion import green_function
from pogf_geodetic_suite.modeling.profile2d import COLUMNS, Profile, ProfileData

X = np.array([-120, -90, -60, -40, -25, -12, -4, 3, 9, 20, 35, 55, 80, 110.0])
SEARCH = Search(np.arange(-5, 5.5, 0.5), np.arange(1, 41.0))
AZIMUTH = 73.0


def locked(x, rate, depth, x0=0.0):
    return rate * np.arctan((x - x0) / depth) / np.pi


def profile_data(v, x=X, err=1.0):
    return ProfileData(np.array([f"S{i:03d}" for i in range(len(x))]), x, v, np.full(len(x), err))


def table(v, x=X, err=1.0):
    """A velocity table whose stations sit on the profile and move only across it."""
    a = np.radians(AZIMUTH)
    df = pd.DataFrame({c: np.zeros(len(x)) for c in COLUMNS})
    df["sites"] = [f"S{i:03d}" for i in range(len(x))]
    df["Ecoord"], df["Ncoord"] = x * 1000 * np.sin(a), x * 1000 * np.cos(a)
    df["velocity"], df["azimuth"] = np.abs(v), np.where(v >= 0, AZIMUTH - 90, AZIMUTH + 90)
    df["erreast"] = df["errnorth"] = err
    return df


def run(v, **kw):
    kw.setdefault("n_samples", 100)
    return interseismic.run(table(v), Profile(AZIMUTH, (0.0, 0.0)), kw.pop("search", SEARCH), **kw)


def test_the_arctangent_is_the_ported_kernel():
    """A block step less the back-slip of a vertical patch from the surface to D."""
    for depth in (10.0, 20.0):
        patch = green_function(1e-3, depth, 90.0, X)
        want = locked(X, 1.0, depth) + 0.5 - (X >= 0)
        assert np.abs(patch - want).max() < 3e-3


def test_exact_data_gives_the_model_back():
    v = 2.0 + 0.03 * X + locked(X, 30, 15, 1.5)
    f = fit(profile_data(v), "locked", SEARCH, trend_limit=None)
    assert (f.depth, f.x0) == (15.0, 1.5)
    assert [f.rate, f.trend, f.offset] == pytest.approx([30, 0.03, 2.0], abs=1e-6)
    assert f.chi2 == pytest.approx(0, abs=1e-9)
    assert f.n_parameters == 5 and f.dof == 9 and f.at_edge == ()


def test_a_right_lateral_fault_has_a_negative_rate():
    assert fit(profile_data(locked(X, -20, 15)), "locked", SEARCH).rate == pytest.approx(
        -20, abs=1e-6
    )


def test_without_the_trend_regional_strain_is_put_into_the_rate():
    d = profile_data(locked(X, 30, 15) + 0.02 * X)
    assert fit(d, "locked", SEARCH, trend=False).rate > 1.15 * 30
    assert fit(d, "locked", SEARCH).rate == pytest.approx(30, abs=1e-6)


@pytest.mark.parametrize("where", [90, -100])
def test_a_distant_second_fault_overstates_the_rate_without_the_trend(where):
    d = profile_data(locked(X, 30, 20) + locked(X, 10, 15, where))
    assert fit(d, "locked", SEARCH, trend=False).rate > 1.25 * 30


@pytest.mark.parametrize("where", [90, -100])
def test_the_limit_keeps_the_trend_from_overcorrecting_for_a_distant_second_fault(where):
    """A second fault is not a straight line: a free trend makes the rate too slow."""
    d = profile_data(locked(X, 30, 20) + locked(X, 10, 15, where))
    assert fit(d, "locked", SEARCH, trend_limit=None).rate < 0.95 * 30
    f = fit(d, "locked", SEARCH)
    assert 0.97 * 30 < f.rate < 1.15 * 30 < fit(d, "locked", SEARCH, trend=False).rate
    assert f.trend_at_limit and f.trend == pytest.approx(interseismic.TREND_LIMIT)


@pytest.mark.parametrize("model", interseismic.MODELS)
def test_the_limited_trend_is_the_best_one_allowed(model):
    """Checked against holding the trend at every allowed value in turn."""
    rng = np.random.default_rng(4)
    d = profile_data(locked(X, 30, 15) - 0.4 * X + rng.normal(0, 1, len(X)), err=0.7)
    one = Search(np.array([0.0]), np.array([15.0]))
    f = fit(d, model, one)
    by_hand = [
        fit(ProfileData(d.sites, d.x_km, d.v_orth - t * d.x_km, d.err), model, one, trend=False)
        for t in np.linspace(-interseismic.TREND_LIMIT, interseismic.TREND_LIMIT, 41)
    ]
    best = min(by_hand, key=lambda b: b.chi2)
    assert f.trend_at_limit
    assert f.chi2 == pytest.approx(best.chi2)
    assert f.offset == pytest.approx(best.offset)
    if model != "none":
        assert f.rate == pytest.approx(best.rate)


def test_the_trend_does_not_cure_a_nearby_second_fault():
    """60 km away the profile bends, and both fits are far too fast. Kept as a known limit."""
    d = profile_data(locked(X, 30, 20) + locked(X, 8, 15, 60))
    assert fit(d, "locked", SEARCH).rate > 1.25 * 30


def test_the_run_warns_when_the_rate_depends_on_the_trend():
    v = locked(X, 30, 15)
    assert not any("regional trend" in w for w in run(v).warnings)
    assert any(
        "depends on the regional trend" in w for w in run(v + 0.05 * X, trend_limit=None).warnings
    )


def test_a_trend_at_its_limit_is_said():
    v = locked(X, 30, 15)
    assert not any("at its limit" in w for w in run(v).warnings)
    assert any("trend is at its limit" in w for w in run(v + 0.05 * X).warnings)


def test_labels_say_interim_and_exploratory():
    v = locked(X, 30, 15)
    assert run(v).labels == [INTERIM]
    assert run(v, trend=False).labels == [INTERIM, EXPLORATORY]


def test_a_creeping_fault_is_not_reported_as_locked():
    r = run(np.where(X >= 0, 15.0, -15.0))
    assert r.fits["creep"].rate == pytest.approx(30, abs=1e-6)
    assert (
        "Use another model: a fault creeping to the surface fits better than a locked one."
        in r.warnings
    )


def test_a_creeping_fault_gets_its_own_uncertainty():
    """The locked model's interval misses the true rate here, so it can't stand in."""
    noise = np.random.default_rng(2).normal(0, 0.5, len(X))
    r = run(np.where(X >= -8, 15.0, -15.0) + noise)
    assert r.bootstrap.intervals().loc["rate", "low"] > 30
    creep = r.creep_bootstrap.intervals()
    assert creep.loc["rate", "low"] < 30 < creep.loc["rate", "high"]
    assert "depth" not in creep.index
    assert any("positions of the creeping fault, around -4.5 km" in w for w in r.warnings)


def test_a_creeping_fault_between_two_stations_is_not_pinned_to_one_position():
    """Every position between two stations fits the same, so none may look certain."""
    x = np.array([-60, -45, -30, -20, -10, 10, 20, 30, 45, 60.0])
    data = profile_data(np.where(x >= 0, 15.0, -15.0), x)
    f = fit(data, "creep", SEARCH)
    assert f.x0 == 0.0 and f.at_edge == ("x0",)
    spread = bootstrap(data, SEARCH, model="creep", n_samples=200).intervals().loc["x0"]
    assert spread["low"] < -4 and spread["high"] > 4


def test_no_fault_is_said_to_be_unresolved():
    assert any("no fault" in w for w in run(1.0 + 0.02 * X).warnings)


def test_a_depth_search_short_of_35_km_is_flagged():
    v = locked(X, 30, 15)
    short = Search(SEARCH.x0, np.arange(1, 21.0))
    assert any("10 to 35 km" in w for w in run(v, search=short).warnings)
    assert not any("10 to 35 km" in w for w in run(v).warnings)


def test_a_depth_at_the_end_of_its_search_is_flagged():
    r = run(locked(X, 30, 30), search=Search(SEARCH.x0, np.arange(1, 21.0)))
    assert r.fits["locked"].at_edge == ("depth",)
    assert any("end of its search range" in w for w in r.warnings)


def test_bootstrap_is_repeatable_and_brackets_the_truth():
    rng = np.random.default_rng(1)
    d = profile_data(locked(X, 30, 15) + rng.normal(0, 0.5, len(X)), err=0.5)
    a, b = (bootstrap(d, SEARCH, n_samples=300, seed=7) for _ in range(2))
    pd.testing.assert_frame_equal(a.picks, b.picks)
    assert len(a.picks) == 300
    iv = a.intervals()
    assert iv.loc["rate", "low"] < 30 < iv.loc["rate", "high"]


def test_a_batch_fit_equals_a_fit_of_the_repeated_stations():
    """Resampling is done with weights; it must equal really repeating the rows."""
    rng = np.random.default_rng(3)
    d = profile_data(locked(X, 30, 15) + rng.normal(0, 1, len(X)))
    counts = np.array([2, 0, 1, 1, 3, 0, 1, 1, 0, 2, 1, 1, 0, 1])
    A = interseismic._design("locked", d.x_km, SEARCH, True)
    _, chi2 = interseismic._solve(A, d.v_orth[None], (counts / d.err**2)[None])
    f = fit(d.take(np.repeat(np.arange(len(X)), counts)), "locked", SEARCH)
    assert chi2.min() == pytest.approx(f.chi2, rel=1e-6)


def test_the_error_floor_and_the_reference():
    df = table(locked(X, 30, 15), err=0.01)
    d = interseismic.prepare(df, Profile(AZIMUTH, (0.0, 0.0)), reference="S003")
    assert "S003" not in d.sites and len(d) == len(X) - 1
    assert (d.err == 0.5).all()


def test_a_reference_outside_the_band_is_accepted_and_a_wrong_name_is_not():
    df = table(locked(X, 30, 15))
    df.loc[3, ["Ecoord", "Ncoord"]] = [9e6, 9e6]
    prof = Profile(AZIMUTH, (0.0, 0.0))
    assert len(interseismic.prepare(df, prof, reference="S003")) == len(X) - 1
    with pytest.raises(ValueError, match="S999 is not in the velocity table"):
        interseismic.prepare(df, prof, reference="S999")


def test_an_unnamed_reference_station_is_not_fitted_as_a_measurement():
    df = table(locked(X, 30, 15))
    df.loc[6, ["velocity", "erreast", "errnorth"]] = 0.0
    prof = Profile(AZIMUTH, (0.0, 0.0))
    with pytest.raises(ValueError, match="no velocity error: S006"):
        interseismic.prepare(df, prof, reference=None)
    assert len(interseismic.prepare(df, prof, reference="S006")) == len(X) - 1


@pytest.mark.parametrize("column", ["Ecoord", "Ncoord"])
def test_a_station_without_a_position_is_refused_not_dropped(column):
    df = table(locked(X, 30, 15))
    df.loc[2, column] = np.nan
    with pytest.raises(ValueError, match="coordinate"):
        interseismic.prepare(df, Profile(AZIMUTH, (0.0, 0.0)), reference=None)


@pytest.mark.parametrize("n", [4, 6])
def test_too_few_stations_are_refused(n):
    with pytest.raises(ValueError, match="too few"):
        fit(profile_data(locked(X[:n], 30, 15), X[:n]), "locked", SEARCH)


def test_stations_all_on_one_side_cannot_make_a_creep_model():
    x = np.linspace(20, 150, 10)
    with pytest.raises(ValueError, match="across the fault"):
        fit(profile_data(locked(x, 30, 15), x), "creep", SEARCH)


def test_bad_tables_are_refused():
    df = table(locked(X, 30, 15))
    prof = Profile(AZIMUTH, (0.0, 0.0))
    with pytest.raises(ValueError, match="more than once: S000"):
        interseismic.prepare(pd.concat([df, df.iloc[:1]]), prof, reference=None)
    df.loc[2, "erreast"] = np.nan
    with pytest.raises(ValueError, match="missing"):
        interseismic.prepare(df, prof, reference=None)


@pytest.mark.parametrize("depth", [[0.0, 5.0], [5.0, 5.0], [], [np.nan]])
def test_bad_searches_are_refused(depth):
    with pytest.raises(ValueError):
        Search(np.array([0.0]), np.array(depth))


def test_recovery_shows_a_depth_the_stations_cannot_find():
    far = np.array([-150, -130, -110, -90, -70, 70, 90, 110, 130, 150.0])
    truth = fit(profile_data(locked(X, 30, 15)), "locked", SEARCH)
    poor = interseismic.recovery(profile_data(far * 0, far), truth, SEARCH)
    good = interseismic.recovery(profile_data(X * 0), truth, SEARCH)
    width = lambda t: t.loc["depth", "high"] - t.loc["depth", "low"]  # noqa: E731
    assert width(poor) > width(good)


def test_every_default_has_a_source_and_a_usable_search():
    lo, hi = interseismic.DEPTH_MUST_COVER
    depth = parse_axis(fault_defaults.DEPTH_SEARCH, "depth")
    assert depth[0] <= lo and depth[-1] >= hi
    keys = [s.key for s in fault_defaults.SEGMENTS]
    assert len(set(keys)) == len(keys)
    for s in fault_defaults.SEGMENTS:
        assert Search(parse_axis(s.x0_search, "x0"), depth).covers_depths()
        for v in (s.azimuth, s.depth, s.rate):
            if v is not None:
                assert v.source and v.read in fault_defaults.READ and v.low <= v.default <= v.high
    assert fault_defaults.as_dict()["label"] == "literature, not fitted"


# --- what the stations could resolve ------------------------------------------------------

LITERATURE = (15.0, 10.0, 25.0)


def gated(v, x=X, **kw):
    kw.setdefault("n_samples", 50)
    kw.setdefault("literature_depth", LITERATURE)
    return interseismic.run_gated(table(v, x), Profile(AZIMUTH, (0.0, 0.0)), SEARCH, **kw)


# Far stations only: a rate, but no near ones to place the locking depth.
FAR = np.array([-115, -95, -75, -45, 45, 75, 95, 115.0])


def test_expected_errors_match_a_simulation():
    """The linearised rate error against refits of simulated velocities, at a fixed trace."""
    c = interseismic.coverage(profile_data(X * 0))
    truth = fit(profile_data(locked(X, 20, 20)), "locked", Search([0.0], [20.0]), trend=False)
    fine = Search(np.array([0.0]), np.arange(1, 60, 0.5))
    got = interseismic.recovery(profile_data(X * 0), truth, fine, n_samples=2000)
    for name, sigma in (("rate", c.sigma_rate), ("depth", c.sigma_depth)):
        half = (got.loc[name, "high"] - got.loc[name, "low"]) / 2
        assert half / 1.96 == pytest.approx(sigma, rel=0.3)


def test_the_tiers():
    tier = lambda x: interseismic.coverage(profile_data(x * 0, x)).tier  # noqa: E731
    assert tier(X) == interseismic.RATE_AND_DEPTH
    assert tier(FAR) == interseismic.RATE_ONLY
    assert tier(np.array([-60, -50, 40, 45.0])) == interseismic.NEITHER
    assert tier(np.linspace(5, 100, 20)) == interseismic.NEITHER  # one side only


@pytest.mark.parametrize(
    ("x", "tier"),
    [
        ([-100, -15, 15, 100], interseismic.NEITHER),
        ([-100, -60, -15, 15, 100], interseismic.NEITHER),
        ([-100, -20, -10, 10, 20, 100], interseismic.RATE_ONLY),
        ([-100, -20, -10, 5, 10, 20, 100], interseismic.RATE_AND_DEPTH),
    ],
)
def test_a_tier_is_only_given_to_enough_stations_to_fit_it(x, tier):
    """Well-placed stations, but the fit needs a minimum number of them too."""
    x = np.array(x, float)
    c = interseismic.coverage(profile_data(x * 0, x))
    assert c.sigma_rate <= interseismic.COVERAGE_LIMITS["rate_with_depth"]
    assert c.sigma_depth <= interseismic.COVERAGE_LIMITS["depth"]
    assert c.tier == tier
    if tier == interseismic.NEITHER:
        with pytest.raises(interseismic.NotResolvableError, match="too few stations"):
            gated(locked(x, 30, 15), x)
    else:
        assert gated(locked(x, 30, 15), x).fits["locked"].rate == pytest.approx(30, abs=1)


def test_coverage_ignores_the_velocities_and_very_small_errors():
    a = interseismic.coverage(profile_data(X * 0, err=0.1))
    assert a == interseismic.coverage(profile_data(locked(X, 30, 15), err=1.0))


def test_a_layout_that_resolves_depth_gets_a_free_depth():
    r = gated(locked(X, 30, 12))
    assert len(r.settings["depth"]) == 40 and r.depth_ends == []
    assert r.fits["locked"].depth == 12


def test_a_rate_only_layout_holds_the_literature_depth():
    r = gated(locked(FAR, 30, 15), FAR)
    assert r.coverage[0].tier == interseismic.RATE_ONLY
    assert r.settings["depth"] == [15.0] and r.fits["locked"].rate == pytest.approx(30, abs=0.5)
    assert [f.depth for f in r.depth_ends] == [10.0, 25.0]
    assert r.depth_ends[0].rate < r.fits["locked"].rate < r.depth_ends[1].rate
    assert not any("10 to 35 km" in w or "depth is not resolved" in w for w in r.warnings)


def test_a_literature_depth_of_zero_is_held_at_1_km():
    r = gated(locked(FAR, 30, 15), FAR, literature_depth=(0.0, 0.0, 3.0))
    assert r.settings["depth"] == [1.0] and [f.depth for f in r.depth_ends] == [1.0, 3.0]


def test_nothing_is_fitted_where_neither_resolves():
    x = np.linspace(5, 100, 20)
    with pytest.raises(interseismic.NotResolvableError, match="one side of the fault") as e:
        gated(locked(x, 30, 15), x)
    assert len(e.value.coverage) == 3


def test_stations_past_the_profiles_length_are_not_used():
    r = gated(locked(X, 30, 15), reach_km=100.0)
    assert np.abs(r.data.x_km).max() <= 100 and len(r.data) == 12


def test_the_misfit_curve_bottoms_at_the_fitted_depth():
    r = gated(locked(X, 30, 15))
    m = r.misfit
    assert list(m["depth"]) == list(range(1, 41))
    assert m.loc[m["chi2"].idxmin(), "depth"] == r.fits["locked"].depth
    assert {"rate", "x0", "chi2_no_trend", "rate_no_trend"} <= set(m.columns)


def test_a_wide_depth_range_is_called_unresolved():
    noise = np.random.default_rng(3).normal(0, 6, len(X))
    r = run(locked(X, 15, 20) + noise)
    low, high = r.bootstrap.intervals().loc["depth", ["low", "high"]]
    assert high - low > interseismic.DEPTH_WIDE_KM
    assert any("depth is not resolved" in w for w in r.warnings)
