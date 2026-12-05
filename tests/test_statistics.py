"""VER-05, VER-06: статистичний аналіз (SRS-FUN-30…38, SRS-FUN-42, SRS-NFR-ACC-03)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy import stats

from mcunc.domain import statistics as sa
from mcunc.domain.models import VacuumModel
from mcunc.domain.seeds import AuxStream, aux_generator
from mcunc.domain.types import IntegratorSettings, Quantity, SimulationSettings

Y = np.random.default_rng(3).gamma(3.0, 2.0, size=50_000)


@pytest.mark.req("SRS-FUN-30")
@pytest.mark.req("SRS-FUN-31")
@pytest.mark.req("SRS-FUN-32")
def test_summary_matches_reference_implementations() -> None:
    s = sa.summarize(np.append(Y, [np.nan, np.nan]), [0.05, 0.5, 0.95])
    assert s.sample_size == Y.size
    rel = 1e-12
    assert s.mean == pytest.approx(float(np.mean(Y)), rel=rel)
    assert s.median == pytest.approx(float(np.median(Y)), rel=rel)
    assert s.variance == pytest.approx(float(np.var(Y, ddof=1)), rel=rel)
    assert s.std == pytest.approx(float(np.std(Y, ddof=1)), rel=rel)
    assert s.skewness == pytest.approx(float(stats.skew(Y, bias=False)), rel=rel)
    assert s.kurtosis == pytest.approx(float(stats.kurtosis(Y, bias=False)), rel=rel)
    assert s.std_error_mean == pytest.approx(s.std / math.sqrt(Y.size), rel=rel)
    assert [v for _, v in s.quantiles] == pytest.approx(list(np.quantile(Y, [0.05, 0.5, 0.95])), rel=rel)


@pytest.mark.req("SRS-FUN-32")
@settings(max_examples=60, deadline=None)
@given(levels=st.lists(st.floats(0.001, 0.999), min_size=1, max_size=10, unique=True))
def test_quantiles_monotone(levels: list[float]) -> None:
    values = [v for _, v in sa.summarize(Y[:2000], levels).quantiles]
    assert values == sorted(values)


@pytest.mark.req("SRS-FUN-33")
def test_shortest_coverage_interval() -> None:
    ci = sa.shortest_coverage_interval(Y, 0.95)
    inside = np.mean((Y >= ci.lower) & (Y <= ci.upper))
    assert inside == pytest.approx(0.95, abs=1 / Y.size + 1e-12)
    sym = sa.finite(Y)
    lo, hi = np.quantile(sym, [0.025, 0.975])
    assert ci.upper - ci.lower < hi - lo  # асиметричний розподіл: найкоротший вужчий за симетричний
    normal = np.random.default_rng(1).normal(size=200_000)
    ci_n = sa.shortest_coverage_interval(normal, 0.95)
    assert ci_n.lower == pytest.approx(-1.96, abs=0.03) and ci_n.upper == pytest.approx(1.96, abs=0.03)


@pytest.mark.req("SRS-FUN-34")
def test_student_interval() -> None:
    y = Y[:30]
    ci = sa.student_interval(y, 0.9)
    ref = stats.t.interval(0.9, df=29, loc=y.mean(), scale=stats.sem(y))
    assert (ci.lower, ci.upper) == pytest.approx(ref, rel=1e-12)


@pytest.mark.req("SRS-FUN-35")
def test_bootstrap_interval_close_to_student() -> None:
    y = Y[:5000]
    boot = sa.bootstrap_interval(y, 0.95, 2000, aux_generator(1, AuxStream.BOOTSTRAP))
    t = sa.student_interval(y, 0.95)
    assert boot.bootstrap_resamples == 2000
    assert boot.lower == pytest.approx(t.lower, abs=0.05) and boot.upper == pytest.approx(t.upper, abs=0.05)
    big = sa.bootstrap_interval(Y, 0.95, 100_000, aux_generator(1, AuxStream.BOOTSTRAP))  # m-out-of-n
    t_big = sa.student_interval(Y, 0.95)
    assert (big.upper - big.lower) == pytest.approx(t_big.upper - t_big.lower, rel=0.1)


@pytest.mark.req("SRS-FUN-36")
def test_dispersion_ellipse() -> None:
    rng = np.random.default_rng(2)
    cov = np.array([[400.0, 120.0], [120.0, 100.0]])
    xz = rng.multivariate_normal([1000.0, 5.0], cov, size=200_000)
    e = sa.dispersion_ellipse(xz[:, 0], xz[:, 1], 0.95)
    evals, evecs = np.linalg.eigh(cov)
    k = math.sqrt(stats.chi2.ppf(0.95, 2))
    assert e.semi_major == pytest.approx(k * math.sqrt(evals[1]), rel=0.01)
    assert e.semi_minor == pytest.approx(k * math.sqrt(evals[0]), rel=0.01)
    assert e.angle_rad == pytest.approx(math.atan2(evecs[1, 1], evecs[0, 1]) % math.pi, abs=0.01)
    # частка точок усередині еліпса ≈ p
    d = xz - [e.center_x, e.center_z]
    c, s = math.cos(e.angle_rad), math.sin(e.angle_rad)
    u, v = d[:, 0] * c + d[:, 1] * s, -d[:, 0] * s + d[:, 1] * c
    assert np.mean((u / e.semi_major) ** 2 + (v / e.semi_minor) ** 2 <= 1) == pytest.approx(0.95, abs=0.005)


@pytest.mark.req("SRS-FUN-37")
def test_normality_tests() -> None:
    rng = aux_generator(7, AuxStream.SHAPIRO_SUBSAMPLE)
    normal = np.random.default_rng(4).normal(size=40_000)
    res = {t.test: t for t in sa.normality_tests(normal, rng)}
    assert res["DAGOSTINO_PEARSON"].sample_size == 40_000 and res["SHAPIRO_WILK"].sample_size == 5000
    assert res["DAGOSTINO_PEARSON"].p_value == pytest.approx(stats.normaltest(normal).pvalue, rel=1e-12)
    skewed = {t.test: t for t in sa.normality_tests(Y, rng)}
    assert skewed["DAGOSTINO_PEARSON"].p_value < 1e-6 and skewed["SHAPIRO_WILK"].p_value < 1e-6


@pytest.mark.req("SRS-FUN-42")
def test_convergence_curve() -> None:
    pts = sa.convergence_curve(Y, points=30)
    ns = [p.n for p in pts]
    assert ns[0] == 2 and ns[-1] == Y.size and ns == sorted(ns)
    for p in pts[::5]:
        assert p.mean == pytest.approx(float(Y[: p.n].mean()), rel=1e-9)
        assert p.std == pytest.approx(float(Y[: p.n].std(ddof=1)), rel=1e-6)
        assert p.std_error_mean == pytest.approx(p.std / math.sqrt(p.n), rel=1e-12)


@pytest.mark.req("SRS-FUN-38")
@pytest.mark.req("SRS-NFR-ACC-03")
def test_ci_coverage_m1_1000_repeats() -> None:
    """Покриття 95 % ДІ середнього дальності M1 у 1000 повторах (фіксований seed): 93–97 %."""
    model = VacuumModel()
    settings_ = SimulationSettings(IntegratorSettings("RK4", step_s=0.05))
    rng = aux_generator(2026, AuxStream.COVERAGE_STUDY)
    repeats, n = 1000, 200
    v0 = rng.normal(100.0, 2.0, size=(repeats, n))
    x = np.column_stack([v0.ravel(), np.full(v0.size, 40.0), np.zeros(v0.size)])
    r = model.evaluate(x, settings_).values[Quantity.RANGE].reshape(repeats, n)
    true_mean = (100.0**2 + 2.0**2) * math.sin(math.radians(80.0)) / 9.80665
    coverage = sa.ci_coverage(true_mean, r, 0.95)
    assert 0.93 <= coverage <= 0.97
