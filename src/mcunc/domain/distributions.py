"""SampleGenerator: розподіли вхідних величин і гауссова копула (SRS-FUN-14…18).

Кожен розподіл реалізує стратегію ``DistributionStrategy``: перевірку параметрів,
перетворення стандартної нормальної величини ``z`` у значення ``x = F⁻¹(Φ(z))``,
моменти (для GUM, алгоритм A3) і носій. Для нормального, логнормального та Вейбула
перетворення виконується без проміжного ``u = Φ(z)``, що зберігає точність у хвостах.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Protocol

import numpy as np
from scipy import special, stats

from mcunc.domain.errors import invalid_argument
from mcunc.domain.types import CorrelationSpec, DistributionSpec, FloatArray, InputSpec

_U_EPS = 1e-15


class DistributionStrategy(Protocol):
    """Порт стратегії розподілу (плагін розподілу реалізує ті самі методи, SRS-FUN-10;
    у плагіні додатково ``plugin_kind = "distribution"``)."""

    kind: str
    param_names: tuple[str, ...]

    def validate(self, spec: DistributionSpec, field_path: str) -> None: ...

    def from_normal(self, spec: DistributionSpec, z: FloatArray) -> FloatArray: ...

    def moments(self, spec: DistributionSpec) -> tuple[float, float]: ...

    def support(self, spec: DistributionSpec) -> tuple[float, float]: ...


def _require(cond: bool, field_path: str, name: str, allowed: str) -> None:
    if not cond:
        raise invalid_argument(
            f"{field_path}.{name}",
            f"parameter '{name}' out of range: required {allowed}",
            reason="DISTRIBUTION_PARAMETER_OUT_OF_RANGE",
        )


def _finite(spec: DistributionSpec, field_path: str) -> None:
    for name, value in spec.params:
        _require(math.isfinite(value), field_path, name.lower(), "a finite value")


class Normal:
    kind: str = "NORMAL"
    param_names: tuple[str, ...] = ("MEAN", "STD")

    def validate(self, spec: DistributionSpec, field_path: str) -> None:
        _finite(spec, field_path)
        _require(spec.param("STD") > 0, field_path, "std", "std > 0")

    def from_normal(self, spec: DistributionSpec, z: FloatArray) -> FloatArray:
        return spec.param("MEAN") + spec.param("STD") * z

    def moments(self, spec: DistributionSpec) -> tuple[float, float]:
        return spec.param("MEAN"), spec.param("STD")

    def support(self, spec: DistributionSpec) -> tuple[float, float]:
        return -math.inf, math.inf


class Uniform:
    kind: str = "UNIFORM"
    param_names: tuple[str, ...] = ("LOWER", "UPPER")

    def validate(self, spec: DistributionSpec, field_path: str) -> None:
        _finite(spec, field_path)
        _require(spec.param("LOWER") < spec.param("UPPER"), field_path, "lower", "lower < upper")

    def from_normal(self, spec: DistributionSpec, z: FloatArray) -> FloatArray:
        a, b = spec.param("LOWER"), spec.param("UPPER")
        return np.asarray(a + (b - a) * special.ndtr(z), dtype=np.float64)

    def moments(self, spec: DistributionSpec) -> tuple[float, float]:
        a, b = spec.param("LOWER"), spec.param("UPPER")
        return 0.5 * (a + b), (b - a) / math.sqrt(12.0)

    def support(self, spec: DistributionSpec) -> tuple[float, float]:
        return spec.param("LOWER"), spec.param("UPPER")


class Triangular:
    kind: str = "TRIANGULAR"
    param_names: tuple[str, ...] = ("LOWER", "MODE", "UPPER")

    def validate(self, spec: DistributionSpec, field_path: str) -> None:
        _finite(spec, field_path)
        a, c, b = spec.param("LOWER"), spec.param("MODE"), spec.param("UPPER")
        _require(a < b, field_path, "lower", "lower < upper")
        _require(a <= c <= b, field_path, "mode", "lower <= mode <= upper")

    def from_normal(self, spec: DistributionSpec, z: FloatArray) -> FloatArray:
        a, c, b = spec.param("LOWER"), spec.param("MODE"), spec.param("UPPER")
        u = special.ndtr(z)
        fc = (c - a) / (b - a)
        left = a + np.sqrt(u * (b - a) * (c - a))
        right = b - np.sqrt((1.0 - u) * (b - a) * (b - c))
        return np.asarray(np.where(u < fc, left, right), dtype=np.float64)

    def moments(self, spec: DistributionSpec) -> tuple[float, float]:
        a, c, b = spec.param("LOWER"), spec.param("MODE"), spec.param("UPPER")
        var = (a * a + b * b + c * c - a * b - a * c - b * c) / 18.0
        return (a + b + c) / 3.0, math.sqrt(var)

    def support(self, spec: DistributionSpec) -> tuple[float, float]:
        return spec.param("LOWER"), spec.param("UPPER")


class TruncatedNormal:
    kind: str = "TRUNCATED_NORMAL"
    param_names: tuple[str, ...] = ("MEAN", "STD", "LOWER", "UPPER")

    def validate(self, spec: DistributionSpec, field_path: str) -> None:
        _finite(spec, field_path)
        _require(spec.param("STD") > 0, field_path, "std", "std > 0")
        _require(spec.param("LOWER") < spec.param("UPPER"), field_path, "lower", "lower < upper")

    def _ab(self, spec: DistributionSpec) -> tuple[float, float, float, float]:
        mu, sd = spec.param("MEAN"), spec.param("STD")
        return mu, sd, (spec.param("LOWER") - mu) / sd, (spec.param("UPPER") - mu) / sd

    def from_normal(self, spec: DistributionSpec, z: FloatArray) -> FloatArray:
        mu, sd, a, b = self._ab(spec)
        u = special.ndtr(z)
        x = stats.truncnorm.ppf(u, a, b, loc=mu, scale=sd)
        return np.clip(np.asarray(x, dtype=np.float64), spec.param("LOWER"), spec.param("UPPER"))

    def moments(self, spec: DistributionSpec) -> tuple[float, float]:
        mu, sd, a, b = self._ab(spec)
        mean, var = stats.truncnorm.stats(a, b, loc=mu, scale=sd, moments="mv")
        return float(mean), math.sqrt(float(var))

    def support(self, spec: DistributionSpec) -> tuple[float, float]:
        return spec.param("LOWER"), spec.param("UPPER")


class Lognormal:
    kind: str = "LOGNORMAL"
    param_names: tuple[str, ...] = ("LOG_MEAN", "LOG_STD")

    def validate(self, spec: DistributionSpec, field_path: str) -> None:
        _finite(spec, field_path)
        _require(spec.param("LOG_STD") > 0, field_path, "log_std", "log_std > 0")

    def from_normal(self, spec: DistributionSpec, z: FloatArray) -> FloatArray:
        return np.exp(spec.param("LOG_MEAN") + spec.param("LOG_STD") * z)

    def moments(self, spec: DistributionSpec) -> tuple[float, float]:
        m, s = spec.param("LOG_MEAN"), spec.param("LOG_STD")
        mean = math.exp(m + 0.5 * s * s)
        return mean, mean * math.sqrt(math.expm1(s * s))

    def support(self, spec: DistributionSpec) -> tuple[float, float]:
        return 0.0, math.inf


class Weibull:
    kind: str = "WEIBULL"
    param_names: tuple[str, ...] = ("SHAPE", "SCALE", "LOCATION")

    def validate(self, spec: DistributionSpec, field_path: str) -> None:
        _finite(spec, field_path)
        _require(spec.param("SHAPE") > 0, field_path, "shape", "shape > 0")
        _require(spec.param("SCALE") > 0, field_path, "scale", "scale > 0")

    def from_normal(self, spec: DistributionSpec, z: FloatArray) -> FloatArray:
        k, lam, loc = spec.param("SHAPE"), spec.param("SCALE"), spec.param("LOCATION")
        survival = np.maximum(special.ndtr(-z), 1e-300)  # 1 - Φ(z) без втрати точності
        return np.asarray(loc + lam * np.power(-np.log(survival), 1.0 / k), dtype=np.float64)

    def moments(self, spec: DistributionSpec) -> tuple[float, float]:
        k, lam, loc = spec.param("SHAPE"), spec.param("SCALE"), spec.param("LOCATION")
        g1 = math.gamma(1.0 + 1.0 / k)
        g2 = math.gamma(1.0 + 2.0 / k)
        return loc + lam * g1, lam * math.sqrt(max(g2 - g1 * g1, 0.0))

    def support(self, spec: DistributionSpec) -> tuple[float, float]:
        return spec.param("LOCATION"), math.inf


class Empirical:
    """Емпіричний розподіл: обернена емпірична функція розподілу з лінійною інтерполяцією
    між порядковими статистиками (SRS-FUN-15)."""

    kind: str = "EMPIRICAL"
    param_names: tuple[str, ...] = ()

    def validate(self, spec: DistributionSpec, field_path: str) -> None:
        values = spec.empirical or ()
        if len(values) < 2:
            raise invalid_argument(f"{field_path}.values_f64le", "at least 2 values required",
                                   reason="DISTRIBUTION_PARAMETER_OUT_OF_RANGE")
        if not all(math.isfinite(v) for v in values):
            raise invalid_argument(f"{field_path}.values_f64le", "all values must be finite",
                                   reason="DISTRIBUTION_PARAMETER_OUT_OF_RANGE")
        if min(values) == max(values):
            raise invalid_argument(f"{field_path}.values_f64le", "values must not be all equal",
                                   reason="DISTRIBUTION_PARAMETER_OUT_OF_RANGE")

    def _sorted(self, spec: DistributionSpec) -> FloatArray:
        return np.sort(np.asarray(spec.empirical, dtype=np.float64))

    def from_normal(self, spec: DistributionSpec, z: FloatArray) -> FloatArray:
        values = self._sorted(spec)
        u = special.ndtr(z)
        pos = u * (values.size - 1)
        return np.asarray(np.interp(pos, np.arange(values.size, dtype=np.float64), values), dtype=np.float64)

    def moments(self, spec: DistributionSpec) -> tuple[float, float]:
        values = self._sorted(spec)
        return float(values.mean()), float(values.std(ddof=0))

    def support(self, spec: DistributionSpec) -> tuple[float, float]:
        values = self._sorted(spec)
        return float(values[0]), float(values[-1])


BUILTIN_DISTRIBUTIONS: dict[str, DistributionStrategy] = {
    d.kind: d for d in (Normal(), Uniform(), Triangular(), TruncatedNormal(), Lognormal(), Weibull(), Empirical())
}


def validate_distribution(
    spec: DistributionSpec, field_path: str, registry: Mapping[str, DistributionStrategy] | None = None
) -> None:
    """Перевіряє тип і параметри розподілу (SRS-FUN-18)."""
    strategies = registry if registry is not None else BUILTIN_DISTRIBUTIONS
    strategy = strategies.get(spec.kind)
    if strategy is None:
        raise invalid_argument(f"{field_path}.kind", f"unknown distribution '{spec.kind}'",
                               reason="DISTRIBUTION_UNKNOWN")
    missing = [n for n in strategy.param_names if n not in spec.param_dict]
    if missing:
        raise invalid_argument(f"{field_path}.{missing[0].lower()}", "parameter is required",
                               reason="DISTRIBUTION_PARAMETER_OUT_OF_RANGE")
    strategy.validate(spec, field_path)


def validate_correlation_matrix(matrix: FloatArray) -> FloatArray:
    """Перевіряє повну кореляційну матрицю і повертає нижній множник Холецького (SRS-FUN-17).

    Матриця відхиляється, якщо вона не симетрична, не має одиничної діагоналі або не є
    додатно визначеною.
    """
    r = np.asarray(matrix, dtype=np.float64)
    if r.ndim != 2 or r.shape[0] != r.shape[1]:
        raise invalid_argument("correlations", "matrix must be square", reason="CORRELATION_NOT_SQUARE")
    if not np.all(np.isfinite(r)):
        raise invalid_argument("correlations", "matrix must be finite", reason="CORRELATION_NOT_FINITE")
    if not np.allclose(r, r.T, rtol=0.0, atol=1e-12):
        raise invalid_argument("correlations", "matrix must be symmetric", reason="CORRELATION_NOT_SYMMETRIC")
    if not np.allclose(np.diag(r), 1.0, rtol=0.0, atol=1e-12):
        raise invalid_argument("correlations", "diagonal must be 1", reason="CORRELATION_DIAGONAL_NOT_UNIT")
    try:
        return np.linalg.cholesky(r)
    except np.linalg.LinAlgError:
        raise invalid_argument("correlations", "correlation matrix must be positive definite",
                               reason="CORRELATION_NOT_POSITIVE_DEFINITE") from None


def correlation_matrix(inputs: Sequence[InputSpec], correlations: Sequence[CorrelationSpec]) -> FloatArray:
    """Збирає кореляційну матрицю випадкових величин (порядок зростання ordinal)."""
    random_ordinals = [q.ordinal for q in sorted(inputs, key=lambda q: q.ordinal) if q.is_random]
    position = {o: r for r, o in enumerate(random_ordinals)}
    matrix = np.eye(len(random_ordinals))
    for c in correlations:
        if c.i not in position or c.j not in position:
            raise invalid_argument("correlations", "correlations must reference inputs with a distribution",
                                   reason="CORRELATION_REFERENCES_FIXED_INPUT")
        matrix[position[c.i], position[c.j]] = c.rho
        matrix[position[c.j], position[c.i]] = c.rho
    return matrix


def cholesky_for(inputs: Sequence[InputSpec], correlations: Sequence[CorrelationSpec]) -> FloatArray | None:
    """Множник Холецького L для копули або ``None``, якщо кореляцій немає."""
    if not correlations:
        return None
    return validate_correlation_matrix(correlation_matrix(inputs, correlations))


class SampleGenerator:
    """Factory вибірок: незалежні або корельовані (гауссова копула) вхідні величини.

    Порядок споживання генератора фіксований: одна матриця ``standard_normal((m, d_r))``,
    тож вибірка чанка повністю визначається (root_seed, chunk_index, m, конфігурація).
    """

    def __init__(
        self,
        inputs: Sequence[InputSpec],
        cholesky_lower: FloatArray | None = None,
        registry: Mapping[str, DistributionStrategy] | None = None,
    ) -> None:
        self._inputs = tuple(sorted(inputs, key=lambda q: q.ordinal))
        self._random = [q for q in self._inputs if q.is_random]
        self._chol = cholesky_lower
        self._strategies = registry if registry is not None else BUILTIN_DISTRIBUTIONS
        if cholesky_lower is not None and cholesky_lower.shape != (len(self._random), len(self._random)):
            raise ValueError("cholesky factor shape does not match random inputs")

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(q.code for q in self._inputs)

    def standard_normals(self, rng: np.random.Generator, m: int) -> FloatArray:
        z = rng.standard_normal((m, len(self._random)))
        if self._chol is not None:
            z = z @ self._chol.T
        return z

    def transform(self, z: FloatArray) -> FloatArray:
        """Перетворює корельовані стандартні нормальні величини на матрицю m x d."""
        m = z.shape[0]
        x = np.empty((m, len(self._inputs)), dtype=np.float64)
        r = 0
        for col, q in enumerate(self._inputs):
            if q.distribution is None:
                x[:, col] = float(q.fixed_value if q.fixed_value is not None else 0.0)
            else:
                x[:, col] = self._strategies[q.distribution.kind].from_normal(q.distribution, z[:, r])
                r += 1
        return x

    def sample(self, rng: np.random.Generator, m: int) -> FloatArray:
        return self.transform(self.standard_normals(rng, m))

    def transform_uniform(self, u: FloatArray) -> FloatArray:
        """Перетворює незалежні рівномірні величини (план Соболя) на матрицю m x d."""
        z = special.ndtri(np.clip(u, _U_EPS, 1.0 - _U_EPS))
        return self.transform(np.asarray(z, dtype=np.float64))


def input_moments(
    q: InputSpec, registry: Mapping[str, DistributionStrategy] | None = None
) -> tuple[float, float, tuple[float, float]]:
    """Оцінка x̂, стандартна невизначеність u і носій вхідної величини (алгоритм A3)."""
    if q.distribution is None:
        value = float(q.fixed_value if q.fixed_value is not None else 0.0)
        return value, 0.0, (value, value)
    strategy = (registry if registry is not None else BUILTIN_DISTRIBUTIONS)[q.distribution.kind]
    mean, std = strategy.moments(q.distribution)
    return mean, std, strategy.support(q.distribution)


def quantile_of(q: InputSpec, p: float, registry: Mapping[str, DistributionStrategy] | None = None) -> float:
    """Квантиль рівня p вхідної величини (план one-at-a-time)."""
    if q.distribution is None:
        return float(q.fixed_value if q.fixed_value is not None else 0.0)
    strategy = (registry if registry is not None else BUILTIN_DISTRIBUTIONS)[q.distribution.kind]
    z = np.array([float(special.ndtri(p))])
    return float(strategy.from_normal(q.distribution, z)[0])
