"""VER-03: генерація вибірок (SRS-FUN-14…18, SRS-NFR-ACC-05)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy import stats

from mcunc.domain.distributions import (
    SampleGenerator,
    cholesky_for,
    validate_correlation_matrix,
    validate_distribution,
)
from mcunc.domain.errors import McuncError, StatusCode
from mcunc.domain.seeds import ROOT_SEED_MAX, chunk_generator, new_root_seed
from mcunc.domain.types import CorrelationSpec, DistributionSpec, InputSpec

N = 20_000

CASES = [
    (DistributionSpec("NORMAL", (("MEAN", 3.0), ("STD", 2.0))), stats.norm(3.0, 2.0)),
    (DistributionSpec("UNIFORM", (("LOWER", -1.0), ("UPPER", 4.0))), stats.uniform(-1.0, 5.0)),
    (DistributionSpec("TRIANGULAR", (("LOWER", 0.0), ("MODE", 1.0), ("UPPER", 4.0))), stats.triang(0.25, 0.0, 4.0)),
    (DistributionSpec("TRUNCATED_NORMAL", (("MEAN", 0.0), ("STD", 1.0), ("LOWER", -0.5), ("UPPER", 2.0))),
     stats.truncnorm(-0.5, 2.0)),
    (DistributionSpec("LOGNORMAL", (("LOG_MEAN", 0.2), ("LOG_STD", 0.4))), stats.lognorm(0.4, scale=math.exp(0.2))),
    (DistributionSpec("WEIBULL", (("SHAPE", 1.7), ("SCALE", 2.0), ("LOCATION", 0.5))),
     stats.weibull_min(1.7, loc=0.5, scale=2.0)),
]


@pytest.mark.req("SRS-FUN-14")
@pytest.mark.parametrize(("spec", "ref"), CASES, ids=[c[0].kind for c in CASES])
def test_marginals_ks(spec: DistributionSpec, ref: stats.rv_continuous) -> None:
    gen = SampleGenerator([InputSpec(0, "x", "1", None, spec)])
    x = gen.sample(chunk_generator(2024, 0), N)[:, 0]
    assert stats.kstest(x, ref.cdf).pvalue > 0.01


@pytest.mark.req("SRS-FUN-15")
def test_empirical_inverse_cdf() -> None:
    data = tuple(float(v) for v in np.random.default_rng(5).gamma(2.0, 1.5, size=4000))
    gen = SampleGenerator([InputSpec(0, "x", "1", None, DistributionSpec("EMPIRICAL", (), data))])
    x = gen.sample(chunk_generator(1, 0), N)[:, 0]
    assert x.min() >= min(data) and x.max() <= max(data)
    assert stats.ks_2samp(x, np.asarray(data)).pvalue > 0.01


@pytest.mark.req("SRS-FUN-16")
@pytest.mark.req("SRS-NFR-ACC-05")
def test_gaussian_copula_spearman() -> None:
    """Відхилення Спірмена від теоретичного (6/π)·arcsin(ρ/2) ≤ 0,005 при N = 10^6."""
    inputs = [
        InputSpec(0, "a", "1", None, DistributionSpec("NORMAL", (("MEAN", 0.0), ("STD", 1.0)))),
        InputSpec(1, "b", "1", None, DistributionSpec("UNIFORM", (("LOWER", 0.0), ("UPPER", 1.0)))),
        InputSpec(2, "c", "1", None, DistributionSpec("LOGNORMAL", (("LOG_MEAN", 0.0), ("LOG_STD", 0.5)))),
    ]
    corr = [CorrelationSpec(0, 1, 0.6), CorrelationSpec(0, 2, -0.3), CorrelationSpec(1, 2, 0.2)]
    gen = SampleGenerator(inputs, cholesky_for(inputs, corr))
    x = gen.sample(chunk_generator(77, 0), 1_000_000)
    rho_s = stats.spearmanr(x).statistic
    for c in corr:
        expected = 6.0 / math.pi * math.asin(c.rho / 2.0)
        assert abs(rho_s[c.i, c.j] - expected) <= 0.005


@pytest.mark.req("SRS-FUN-17")
@pytest.mark.parametrize(("matrix", "reason"), [
    ([[1.0, 0.5], [0.4, 1.0]], "CORRELATION_NOT_SYMMETRIC"),
    ([[1.0, 0.5], [0.5, 0.9]], "CORRELATION_DIAGONAL_NOT_UNIT"),
    ([[1.0, 0.9, 0.9], [0.9, 1.0, -0.9], [0.9, -0.9, 1.0]], "CORRELATION_NOT_POSITIVE_DEFINITE"),
])
def test_correlation_matrix_rejected(matrix: list[list[float]], reason: str) -> None:
    with pytest.raises(McuncError) as exc:
        validate_correlation_matrix(np.array(matrix))
    assert exc.value.code == StatusCode.INVALID_ARGUMENT and exc.value.reason == reason


@pytest.mark.req("SRS-FUN-18")
@pytest.mark.parametrize(("spec", "field"), [
    (DistributionSpec("NORMAL", (("MEAN", 0.0), ("STD", 0.0))), "std"),
    (DistributionSpec("UNIFORM", (("LOWER", 2.0), ("UPPER", 1.0))), "lower"),
    (DistributionSpec("TRUNCATED_NORMAL", (("MEAN", 0.0), ("STD", 1.0), ("LOWER", 1.0), ("UPPER", 1.0))), "lower"),
    (DistributionSpec("TRIANGULAR", (("LOWER", 0.0), ("MODE", 5.0), ("UPPER", 1.0))), "mode"),
    (DistributionSpec("WEIBULL", (("SHAPE", -1.0), ("SCALE", 1.0), ("LOCATION", 0.0))), "shape"),
])
def test_invalid_parameters_message_names_parameter_and_range(spec: DistributionSpec, field: str) -> None:
    with pytest.raises(McuncError) as exc:
        validate_distribution(spec, "experiment.inputs[0].distribution")
    violation = exc.value.field_violations[0]
    assert violation.field.endswith(field)
    assert field in violation.description and "required" in violation.description


@pytest.mark.req("SRS-FUN-18")
@settings(max_examples=300, deadline=None)
@given(mean=st.floats(allow_nan=True, allow_infinity=True), std=st.floats(allow_nan=True, allow_infinity=True))
def test_normal_parameters_property(mean: float, std: float) -> None:
    spec = DistributionSpec("NORMAL", (("MEAN", mean), ("STD", std)))
    valid = math.isfinite(mean) and math.isfinite(std) and std > 0
    if valid:
        validate_distribution(spec, "d")
    else:
        with pytest.raises(McuncError):
            validate_distribution(spec, "d")


@pytest.mark.req("SRS-FUN-22")
def test_chunk_streams_depend_only_on_index() -> None:
    a = chunk_generator(42, 3).standard_normal(5)
    b = chunk_generator(42, 3).standard_normal(5)
    c = chunk_generator(42, 4).standard_normal(5)
    assert np.array_equal(a, b) and not np.array_equal(a, c)


@pytest.mark.req("SRS-FUN-23")
def test_root_seed_range() -> None:
    seeds = [new_root_seed() for _ in range(200)]
    assert all(0 <= s <= ROOT_SEED_MAX for s in seeds)
    chunk_generator(ROOT_SEED_MAX, 0)
    with pytest.raises(ValueError):
        chunk_generator(ROOT_SEED_MAX + 1, 0)
