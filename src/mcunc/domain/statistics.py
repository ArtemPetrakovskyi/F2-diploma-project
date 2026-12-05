"""StatisticsAnalyzer: статистики, інтервали, еліпс розсіювання, тести нормальності, збіжність
(SRS-FUN-30…38, SRS-FUN-42). Чисті функції над масивами; невдалі траєкторії (NaN) виключаються.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from scipy import stats

from mcunc.domain.types import FloatArray

# Обмеження обсягу bootstrap: n·B ≤ BOOTSTRAP_BUDGET вибраних елементів на величину
BOOTSTRAP_BUDGET = 200_000_000
SHAPIRO_MAX_N = 5000


@dataclass
class QuantityStatistics:
    sample_size: int
    mean: float
    median: float
    variance: float
    std: float
    skewness: float
    kurtosis: float
    std_error_mean: float
    quantiles: list[tuple[float, float]] = field(default_factory=list)


@dataclass(frozen=True)
class IntervalEstimate:
    kind: str  # COVERAGE_SHORTEST | CI_MEAN_STUDENT | CI_BOOTSTRAP_PERCENTILE
    probability: float
    lower: float
    upper: float
    bootstrap_resamples: int | None = None


@dataclass(frozen=True)
class NormalityResult:
    test: str  # DAGOSTINO_PEARSON | SHAPIRO_WILK
    statistic: float
    p_value: float
    sample_size: int


@dataclass(frozen=True)
class Ellipse:
    probability: float
    center_x: float
    center_z: float
    semi_major: float
    semi_minor: float
    angle_rad: float


@dataclass(frozen=True)
class ConvergencePoint:
    n: int
    mean: float
    std: float
    std_error_mean: float


def finite(y: FloatArray) -> FloatArray:
    y = np.asarray(y, dtype=np.float64)
    return y[np.isfinite(y)]


def summarize(y: FloatArray, quantile_levels: Sequence[float]) -> QuantityStatistics:
    """Середнє, медіана, дисперсія, σ, асиметрія, ексцес, SE середнього, квантилі (SRS-FUN-30…32)."""
    y = finite(y)
    n = int(y.size)
    if n < 2:
        raise ValueError("at least 2 finite values are required")
    mean = float(np.mean(y))
    var = float(np.var(y, ddof=1))
    std = math.sqrt(var)
    with np.errstate(all="ignore"):
        skew = float(stats.skew(y, bias=False)) if std > 0 and n > 2 else math.nan
        kurt = float(stats.kurtosis(y, fisher=True, bias=False)) if std > 0 and n > 3 else math.nan
    levels = sorted(float(p) for p in quantile_levels)
    qs = np.quantile(y, levels) if levels else np.empty(0)
    return QuantityStatistics(
        sample_size=n,
        mean=mean,
        median=float(np.median(y)),
        variance=var,
        std=std,
        skewness=skew,
        kurtosis=kurt,
        std_error_mean=std / math.sqrt(n),
        quantiles=[(p, float(v)) for p, v in zip(levels, qs, strict=True)],
    )


def shortest_coverage_interval(y: FloatArray, p: float) -> IntervalEstimate:
    """Найкоротший інтервал охоплення за JCGM 101:2008, 7.7.2 (SRS-FUN-33)."""
    ys = np.sort(finite(y))
    m = ys.size
    q = int(p * m + 0.5)
    q = min(max(q, 1), m)
    widths = ys[q - 1:] - ys[: m - q + 1]
    r = int(np.argmin(widths))
    return IntervalEstimate("COVERAGE_SHORTEST", p, float(ys[r]), float(ys[r + q - 1]))


def student_interval(y: FloatArray, p: float) -> IntervalEstimate:
    """Довірчий інтервал середнього за розподілом Стьюдента (SRS-FUN-34)."""
    y = finite(y)
    n = y.size
    mean = float(np.mean(y))
    se = float(np.std(y, ddof=1)) / math.sqrt(n)
    t = float(stats.t.ppf(0.5 + 0.5 * p, df=n - 1))
    return IntervalEstimate("CI_MEAN_STUDENT", p, mean - t * se, mean + t * se)


def bootstrap_interval(y: FloatArray, p: float, resamples: int, rng: np.random.Generator) -> IntervalEstimate:
    """Bootstrap-інтервал середнього (percentile) з B повторами (SRS-FUN-35).

    Якщо n·B перевищує BOOTSTRAP_BUDGET, використовується m-out-of-n bootstrap
    (Bickel, Götze, van Zwet, 1997): повтори обсягом m = BOOTSTRAP_BUDGET / B з
    масштабуванням відхилень множником √(m/n), що зберігає ширину інтервалу для середнього.
    """
    y = finite(y)
    n = y.size
    mean = float(np.mean(y))
    m = min(n, max(2, BOOTSTRAP_BUDGET // max(resamples, 1)))
    means = np.empty(resamples)
    batch = max(1, min(resamples, 5_000_000 // m))
    for start in range(0, resamples, batch):
        b = min(batch, resamples - start)
        idx = rng.integers(0, n, size=(b, m))
        means[start:start + b] = y[idx].mean(axis=1)
    deviations = (means - mean) * math.sqrt(m / n)
    lo, hi = np.quantile(deviations, [0.5 - 0.5 * p, 0.5 + 0.5 * p])
    return IntervalEstimate("CI_BOOTSTRAP_PERCENTILE", p, mean + float(lo), mean + float(hi), resamples)


def dispersion_ellipse(x: FloatArray, z: FloatArray, p: float) -> Ellipse:
    """Еліпс розсіювання точки падіння для ймовірності p (χ² з 2 ступенями свободи, SRS-FUN-36)."""
    ok = np.isfinite(x) & np.isfinite(z)
    xs, zs = x[ok], z[ok]
    cov = np.cov(np.vstack([xs, zs]), ddof=1)
    evals, evecs = np.linalg.eigh(cov)
    evals = np.clip(evals, 0.0, None)
    k = math.sqrt(-2.0 * math.log(1.0 - p))
    major = evecs[:, 1]
    angle = math.atan2(float(major[1]), float(major[0]))
    if angle <= -math.pi / 2:
        angle += math.pi
    elif angle > math.pi / 2:
        angle -= math.pi
    return Ellipse(p, float(xs.mean()), float(zs.mean()), k * math.sqrt(float(evals[1])),
                   k * math.sqrt(float(evals[0])), angle)


def normality_tests(y: FloatArray, rng: np.random.Generator) -> list[NormalityResult]:
    """D'Agostino–Pearson на повній вибірці і Шапіро–Вілк на підвибірці ≤ 5000 (SRS-FUN-37)."""
    y = finite(y)
    results: list[NormalityResult] = []
    if y.size < 20 or float(np.std(y)) == 0.0:
        return results
    k2, p_k2 = stats.normaltest(y)
    results.append(NormalityResult("DAGOSTINO_PEARSON", float(k2), float(np.clip(p_k2, 0.0, 1.0)), int(y.size)))
    sub = y if y.size <= SHAPIRO_MAX_N else rng.choice(y, size=SHAPIRO_MAX_N, replace=False)
    w, p_w = stats.shapiro(sub)
    results.append(NormalityResult("SHAPIRO_WILK", float(w), float(np.clip(p_w, 0.0, 1.0)), int(sub.size)))
    return results


def convergence_curve(y: FloatArray, points: int = 40) -> list[ConvergencePoint]:
    """Середнє, σ і SE для кумулятивної вибірки на логарифмічній сітці об'ємів (SRS-FUN-42)."""
    y = finite(y)
    n = y.size
    if n < 2:
        return []
    grid = np.unique(np.round(np.logspace(math.log10(2), math.log10(n), points)).astype(np.int64))
    csum = np.cumsum(y)
    shift = float(y[0])
    csq = np.cumsum((y - shift) ** 2)
    cdev = np.cumsum(y - shift)
    out = []
    for k in grid:
        mean = csum[k - 1] / k
        var = max((csq[k - 1] - cdev[k - 1] ** 2 / k) / (k - 1), 0.0)
        std = math.sqrt(var)
        out.append(ConvergencePoint(int(k), float(mean), std, std / math.sqrt(k)))
    return out


def ci_coverage(true_value: float, samples: FloatArray, p: float = 0.95) -> float:
    """Частка повторів (рядків samples), у яких інтервал Стьюдента містить істинне значення (SRS-FUN-38)."""
    hits = 0
    for row in np.atleast_2d(samples):
        ci = student_interval(row, p)
        hits += int(ci.lower <= true_value <= ci.upper)
    return float(hits / np.atleast_2d(samples).shape[0])
