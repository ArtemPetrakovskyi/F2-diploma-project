"""Аналіз результатів запуску: статистика, інтервали, чутливість, GUM, збіжність, дайджести чанків.

Викликається RunExperimentUseCase після успішного завершення алгоритму A1 (UC-02, крок 9).
Усі допоміжні потоки випадкових чисел (bootstrap, підвибірка Шапіро–Вілка) походять від
root_seed запуску, тож повторний запуск дає ті самі результати аналізу (SRS-NFR-REPR-02).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable

import numpy as np

from mcunc.application.ports import RunResults, SampleChunk
from mcunc.domain import gum, sensitivity, statistics
from mcunc.domain.coordinator import CoordinatorResult
from mcunc.domain.models import TrajectoryModel
from mcunc.domain.registry import PluginRegistry
from mcunc.domain.seeds import AuxStream, aux_generator
from mcunc.domain.types import ExperimentConfig, FloatArray, InputSpec, Quantity, RunConfig, RunKind

SOBOL_CI_MAX_RESAMPLES = 1000


def digest(values: FloatArray) -> str:
    return hashlib.sha256(np.ascontiguousarray(values, dtype="<f8").tobytes()).hexdigest()


def sample_chunks(result: CoordinatorResult, store: bool) -> list[SampleChunk]:
    out = []
    for chunk in result.chunks:
        for q in Quantity:
            values = chunk.outputs[q]
            out.append(SampleChunk(q, chunk.chunk_index, int(values.size), digest(values),
                                   values if store else None))
    return out


def _distribution_analysis(res: RunResults, cfg: RunConfig, values: dict[Quantity, FloatArray]) -> None:
    opts = cfg.analysis
    for q, y in values.items():
        y = statistics.finite(y)
        if y.size < 2:
            continue
        res.statistics[q] = statistics.summarize(y, opts.quantile_levels)
        p = opts.coverage_probability
        res.intervals.append((q, statistics.shortest_coverage_interval(y, p)))
        res.intervals.append((q, statistics.student_interval(y, p)))
        if opts.bootstrap_resamples > 0:
            rng = aux_generator(cfg.root_seed, AuxStream.BOOTSTRAP, int(q))
            res.intervals.append((q, statistics.bootstrap_interval(y, p, opts.bootstrap_resamples, rng)))
        for t in statistics.normality_tests(y, aux_generator(cfg.root_seed, AuxStream.SHAPIRO_SUBSAMPLE, int(q))):
            res.normality.append((q, t))
        res.convergence += [(q, c) for c in statistics.convergence_curve(y)]
    x, z = values[Quantity.IMPACT_X], values[Quantity.IMPACT_Z]
    if int(np.sum(np.isfinite(x) & np.isfinite(z))) >= 3:
        probs = opts.ellipse_probabilities or (opts.coverage_probability,)
        res.ellipses = [statistics.dispersion_ellipse(x, z, p) for p in probs]


def _src(res: RunResults, random_inputs: tuple[InputSpec, ...], x_random: FloatArray,
         values: dict[Quantity, FloatArray]) -> None:
    for q, y in values.items():
        for spec, value in zip(random_inputs, sensitivity.src_indices(x_random, y), strict=True):
            res.sensitivity.append((q, sensitivity.IndexEstimate(spec.ordinal, spec.code, "SRC", float(value))))


def _bounds(ci: FloatArray | None, r: int) -> tuple[float | None, float | None]:
    return (float(ci[0, r]), float(ci[1, r])) if ci is not None else (None, None)


def _sobol(res: RunResults, cfg: RunConfig, random_inputs: tuple[InputSpec, ...],
           values: dict[Quantity, FloatArray]) -> None:
    n = 2**cfg.sobol_log2_n
    _distribution_analysis(res, cfg, {q: v[: 2 * n] for q, v in values.items()})  # блоки A і B — вибірка MC
    b = min(cfg.analysis.bootstrap_resamples, SOBOL_CI_MAX_RESAMPLES)
    for q, f in values.items():
        rng = aux_generator(cfg.root_seed, AuxStream.BOOTSTRAP, 100 + int(q))
        s1, st, ci1, cit = sensitivity.sobol_indices(f, n, len(random_inputs), b, cfg.analysis.coverage_probability,
                                                     rng)
        for r, spec in enumerate(random_inputs):
            res.sensitivity.append((q, sensitivity.IndexEstimate(spec.ordinal, spec.code, "SOBOL_FIRST",
                                                                 float(s1[r]), *_bounds(ci1, r))))
            res.sensitivity.append((q, sensitivity.IndexEstimate(spec.ordinal, spec.code, "SOBOL_TOTAL",
                                                                 float(st[r]), *_bounds(cit, r))))


def _oat(res: RunResults, random_inputs: tuple[InputSpec, ...], values: dict[Quantity, FloatArray]) -> None:
    for q, y in values.items():
        for spec, value in zip(random_inputs, sensitivity.oat_effects(y), strict=True):
            res.sensitivity.append((q, sensitivity.IndexEstimate(spec.ordinal, spec.code, "OAT", float(value))))


def analyze(
    exp: ExperimentConfig,
    cfg: RunConfig,
    result: CoordinatorResult,
    model: TrajectoryModel,
    registry: PluginRegistry,
    random_inputs_matrix: Callable[[], FloatArray] | None = None,
) -> RunResults:
    res = RunResults(samples=sample_chunks(result, cfg.analysis.store_samples))
    random_inputs = exp.random_inputs
    all_values = {q: result.values(q) for q in Quantity}
    if cfg.kind == RunKind.MONTE_CARLO:
        _distribution_analysis(res, cfg, all_values)
        if random_inputs and random_inputs_matrix is not None:
            _src(res, random_inputs, random_inputs_matrix(), all_values)
    elif cfg.kind == RunKind.SOBOL:
        _sobol(res, cfg, random_inputs, all_values)
    else:
        _oat(res, random_inputs, all_values)
    if cfg.analysis.validate_against_gum and res.statistics:
        res.gum, coefficients = gum_results(exp, model, registry, res)
        res.sensitivity += coefficients
    return res


def gum_results(
    exp: ExperimentConfig, model: TrajectoryModel, registry: PluginRegistry, res: RunResults
) -> tuple[list[gum.GumQuantityResult], list[tuple[Quantity, sensitivity.IndexEstimate]]]:
    """Алгоритм A3; кидає DerivativeFailedError при нечисловому значенні моделі (EC-13)."""
    mean = {q: s.mean for q, s in res.statistics.items()}
    std = {q: s.std for q, s in res.statistics.items()}
    for q in Quantity:
        mean.setdefault(q, float("nan"))
        std.setdefault(q, 0.0)
    out = gum.validate_against_gum(model, exp.inputs, exp.correlations, exp.settings, mean, std,
                                   registry.distributions)
    codes = {q.ordinal: q.code for q in exp.inputs}
    coefficients = [
        (q, sensitivity.IndexEstimate(ordinal, codes[ordinal], "GUM_COEFFICIENT", value))
        for q, coeffs in out.coefficients.items() for ordinal, value in coeffs.items()
    ]
    return [g for g in out.quantities if g.quantity in res.statistics], coefficients
