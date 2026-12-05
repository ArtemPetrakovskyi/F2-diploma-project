"""SensitivityAnalyzer: індекси Соболя (план Saltelli), SRC, one-at-a-time (SRS-FUN-39…41).

Індекси Соболя: оцінювач першого порядку Saltelli (2010) і повного порядку Jansen (1999) на
центрованих значеннях виходу (інваріантність до зсуву f → f + c) і
плані A, B, AB_i (рядки AB_i — рядки A зі стовпцем i з B). Матриці A і B будуються зі
скрембльованої послідовності Соболя (scipy.stats.qmc) з незалежного потоку SeedManager.
Оцінювання моделі виконує MonteCarloCoordinator (рядки плану розподіляються по чанках).
Індекси Соболя визначено для незалежних вхідних величин, тому для запуску SOBOL кореляції
не допускаються (CreateRun: SOBOL_REQUIRES_INDEPENDENT_INPUTS).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from scipy.stats import qmc

from mcunc.domain.distributions import DistributionStrategy, SampleGenerator, input_moments, quantile_of
from mcunc.domain.models import TrajectoryModel, assemble_model_inputs
from mcunc.domain.types import FloatArray, InputSpec

OAT_LOW_P = 0.15865525393145707  # Φ(−1)
OAT_HIGH_P = 0.8413447460685429  # Φ(+1)


@dataclass(frozen=True)
class IndexEstimate:
    ordinal: int
    code: str
    method: str  # SOBOL_FIRST | SOBOL_TOTAL | SRC | OAT | GUM_COEFFICIENT
    value: float
    ci_lower: float | None = None
    ci_upper: float | None = None


class SobolDesign:
    """План Saltelli: блоки рядків A, B, AB_0 … AB_{d_r−1} по n рядків у порядку входів моделі."""

    def __init__(self, a: FloatArray, b: FloatArray, random_cols: Sequence[int]) -> None:
        self.a = a
        self.b = b
        self.random_cols = tuple(random_cols)
        self.n = a.shape[0]

    @property
    def total_rows(self) -> int:
        return int(self.n * (len(self.random_cols) + 2))

    def rows(self, start: int, stop: int) -> FloatArray:
        idx = np.arange(start, stop)
        block, i = np.divmod(idx, self.n)
        out = np.where((block == 1)[:, None], self.b[i], self.a[i])
        ab = block >= 2
        if ab.any():
            cols = np.asarray(self.random_cols)[block[ab] - 2]
            out[np.nonzero(ab)[0], cols] = self.b[i[ab], cols]
        return np.ascontiguousarray(out)


def make_sobol_design(
    model: TrajectoryModel,
    inputs: Sequence[InputSpec],
    n: int,
    rng: np.random.Generator,
    distributions: Mapping[str, DistributionStrategy] | None = None,
) -> SobolDesign:
    ordered = sorted(inputs, key=lambda q: q.ordinal)
    random_inputs = [q for q in ordered if q.is_random]
    d_r = len(random_inputs)
    gen = SampleGenerator(ordered, None, distributions)
    u = qmc.Sobol(d=2 * d_r, scramble=True, seed=rng).random(n)
    xa = assemble_model_inputs(model, gen.codes, gen.transform_uniform(u[:, :d_r]))
    xb = assemble_model_inputs(model, gen.codes, gen.transform_uniform(u[:, d_r:]))
    index = model.input_index()
    return SobolDesign(xa, xb, [index[q.code] for q in random_inputs])


def sobol_indices(
    f: FloatArray, n: int, d_r: int, resamples: int = 0, p: float = 0.95, rng: np.random.Generator | None = None
) -> tuple[FloatArray, FloatArray, FloatArray | None, FloatArray | None]:
    """Індекси першого й повного порядку з вектора оцінювань плану (довжина n·(d_r + 2)).

    Повертає (S1, ST, CI S1, CI ST); CI — bootstrap percentile (масиви форми 2 x d_r) за B > 0.
    """
    blocks = f.reshape(d_r + 2, n)
    ok = np.all(np.isfinite(blocks), axis=0)
    fa, fb, fab = blocks[0, ok], blocks[1, ok], blocks[2:, ok]

    def estimate(sel: np.ndarray | slice) -> tuple[FloatArray, FloatArray]:
        a, b, ab = fa[sel], fb[sel], fab[:, sel]
        both = np.concatenate([a, b])
        # Центрування не змінює математичне сподівання оцінювача (E[f_ABi − f_A] = 0), але прибирає
        # доданок f̄·(f_ABi − f_A): для балістики f̄ ≫ σ_f (R ≈ 2.8 км при σ ≈ 64 м), і без центрування
        # bootstrap-ДІ індексу першого порядку розширюється на порядки.
        mu = float(np.mean(both))
        a, b, ab = a - mu, b - mu, ab - mu
        var = float(np.var(both, ddof=1))
        if var == 0.0:
            return np.zeros(d_r), np.zeros(d_r)
        first = np.mean(b * (ab - a), axis=1) / var
        total = 0.5 * np.mean((a - ab) ** 2, axis=1) / var
        return first, total

    s1, st = estimate(slice(None))
    if resamples <= 0 or rng is None:
        return s1, st, None, None
    m = fa.size
    boot1 = np.empty((resamples, d_r))
    boott = np.empty((resamples, d_r))
    for r in range(resamples):
        sel = rng.integers(0, m, size=m)
        boot1[r], boott[r] = estimate(sel)
    lo, hi = 0.5 - 0.5 * p, 0.5 + 0.5 * p
    return s1, st, np.quantile(boot1, [lo, hi], axis=0), np.quantile(boott, [lo, hi], axis=0)


def src_indices(x_random: FloatArray, y: FloatArray) -> FloatArray:
    """Стандартизовані регресійні коефіцієнти SRC_i = β_i·σ_xi/σ_y (SRS-FUN-40)."""
    ok = np.isfinite(y) & np.all(np.isfinite(x_random), axis=1)
    x, yy = x_random[ok], y[ok]
    sx = x.std(axis=0, ddof=1)
    sy = float(yy.std(ddof=1))
    if sy == 0.0:
        return np.zeros(x.shape[1])
    with np.errstate(divide="ignore", invalid="ignore"):
        xs = np.where(sx > 0, (x - x.mean(axis=0)) / sx, 0.0)
    ys = (yy - yy.mean()) / sy
    beta, *_ = np.linalg.lstsq(xs, ys, rcond=None)
    return np.where(sx > 0, beta, 0.0)


def oat_design(
    model: TrajectoryModel, inputs: Sequence[InputSpec], distributions: Mapping[str, DistributionStrategy] | None = None
) -> FloatArray:
    """План one-at-a-time: центр x̂ і для кожної випадкової величини рядки з квантилями Φ(∓1)."""
    ordered = sorted(inputs, key=lambda q: q.ordinal)
    codes = [q.code for q in ordered]
    center = np.array([[input_moments(q, distributions)[0] for q in ordered]])
    rows = [center]
    for col, q in enumerate(ordered):
        if not q.is_random:
            continue
        for prob in (OAT_LOW_P, OAT_HIGH_P):
            row = center.copy()
            row[0, col] = quantile_of(q, prob, distributions)
            rows.append(row)
    return assemble_model_inputs(model, codes, np.vstack(rows))


def oat_effects(y: FloatArray) -> FloatArray:
    """Піврізниця виходу між квантилями Φ(+1) і Φ(−1) кожної величини (SRS-FUN-41)."""
    pairs = y[1:].reshape(-1, 2)
    return 0.5 * (pairs[:, 1] - pairs[:, 0])


def sobol_budget(log2_n: int, d_random: int) -> int:
    return int(2**log2_n) * (d_random + 2)


def nan_to_none(value: float) -> float | None:
    return None if not math.isfinite(value) else float(value)
