"""GumValidator: валідація методу Монте-Карло проти GUM (алгоритм A3, SRS-FUN-43…45).

Коефіцієнти чутливості c_i знаходяться центральними скінченними різницями з кроком
h_i = min(κ·u_i, dist_i / 2), κ = 10⁻², за одне пакетне обчислення 2·d_r + 1 траєкторій.
Для моделі M1 додатково обчислюється аналітичний еталон середнього і σ (за наявності
замкненого виразу: нормальні або сталі v0, кут піднесення, азимут без взаємних кореляцій,
висота площини падіння 0).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from mcunc.domain.distributions import DistributionStrategy, input_moments
from mcunc.domain.errors import McuncError, StatusCode
from mcunc.domain.integrators import GRAVITY
from mcunc.domain.models import TrajectoryModel, assemble_model_inputs
from mcunc.domain.types import CorrelationSpec, FloatArray, InputSpec, Quantity, SimulationSettings

KAPPA = 1e-2


class DerivativeFailedError(McuncError):
    def __init__(self, detail: str) -> None:
        super().__init__(StatusCode.FAILED_PRECONDITION, "DERIVATIVE_FAILED", detail)


@dataclass
class GumQuantityResult:
    quantity: Quantity
    y_at_estimate: float
    u_gum: float
    u_mc: float
    rel_deviation: float | None
    mean_shift: float | None
    reference_mean: float | None = None
    reference_std: float | None = None
    model_evaluations: int = 0


@dataclass
class GumResult:
    quantities: list[GumQuantityResult]
    coefficients: dict[Quantity, dict[int, float]] = field(default_factory=dict)  # ordinal -> c_i
    model_evaluations: int = 0


@dataclass
class _DifferenceDesign:
    """Точки центральних різниць: рядок x̂, далі пари x̂ ± h_i e_i для величин з u_i > 0."""

    rows: list[FloatArray]
    row_of: list[int]  # індекс рядка «+» для величини i або −1, якщо u_i = 0
    steps: list[float]

    def coefficients(self, y: FloatArray) -> FloatArray:
        c = np.zeros(len(self.row_of))
        for i, row in enumerate(self.row_of):
            if row >= 0:
                c[i] = (y[row] - y[row + 1]) / (2.0 * self.steps[i])
        return c


def _difference_design(moments: Sequence[tuple[float, float, tuple[float, float]]]) -> _DifferenceDesign:
    """Крок 1 A3: h_i = min(κ·u_i, dist_i / 2), де dist_i — відстань від x̂_i до межі носія."""
    xhat = np.array([m[0] for m in moments])
    design = _DifferenceDesign([xhat.copy()], [], [])
    for i, (mean, ui, (lo, hi)) in enumerate(moments):
        if ui == 0.0:
            design.row_of.append(-1)
            design.steps.append(0.0)
            continue
        dist = min(mean - lo, hi - mean)
        h = min(KAPPA * ui, dist / 2.0) if math.isfinite(dist) else KAPPA * ui
        plus, minus = xhat.copy(), xhat.copy()
        plus[i] += h
        minus[i] -= h
        design.row_of.append(len(design.rows))
        design.steps.append(h)
        design.rows.extend([plus, minus])
    return design


def _correlation_matrix(ordered: Sequence[InputSpec], correlations: Sequence[CorrelationSpec]) -> FloatArray:
    """Кореляційна матриця всіх величин (сталі мають u = 0, тому їхні рядки не впливають на u_GUM)."""
    r = np.eye(len(ordered))
    pos = {q.ordinal: k for k, q in enumerate(ordered)}
    for corr in correlations:
        r[pos[corr.i], pos[corr.j]] = r[pos[corr.j], pos[corr.i]] = corr.rho
    return r


def _ratio(num: float, u_mc: float) -> float | None:
    return num / u_mc if u_mc > 0 else None


def validate_against_gum(
    model: TrajectoryModel,
    inputs: Sequence[InputSpec],
    correlations: Sequence[CorrelationSpec],
    settings: SimulationSettings,
    mc_mean: Mapping[Quantity, float],
    mc_std: Mapping[Quantity, float],
    distributions: Mapping[str, DistributionStrategy] | None = None,
) -> GumResult:
    ordered = sorted(inputs, key=lambda q: q.ordinal)
    moments = [input_moments(q, distributions) for q in ordered]
    u = np.array([m[1] for m in moments])
    design = _difference_design(moments)
    # Крок 2: одне пакетне обчислення 2·d_r + 1 траєкторій
    xm = assemble_model_inputs(model, [q.code for q in ordered], np.vstack(design.rows))
    out = model.evaluate(xm, settings)
    # Крок 3: будь-яка невдала траєкторія робить похідні невизначеними
    if out.n_failed > 0:
        raise DerivativeFailedError(f"{out.n_failed} of {len(design.rows)} finite-difference evaluations failed")
    r = _correlation_matrix(ordered, correlations)
    reference = m1_reference(model, ordered, correlations, settings)
    n_eval = len(design.rows)
    result = GumResult([], {}, n_eval)
    for q in Quantity:
        c = design.coefficients(out.values[q])
        cu = c * u
        u_gum = math.sqrt(max(float(cu @ r @ cu), 0.0))
        u_mc = float(mc_std[q])
        y0 = float(out.values[q][0])
        ref = reference.get(q, (None, None))
        result.quantities.append(GumQuantityResult(
            q, y0, u_gum, u_mc, _ratio(abs(u_mc - u_gum), u_mc), _ratio(abs(float(mc_mean[q]) - y0), u_mc),
            ref[0], ref[1], n_eval))
        result.coefficients[q] = {ordered[i].ordinal: float(c[i]) for i, row in enumerate(design.row_of) if row >= 0}
    return result


def _normal_or_fixed(q: InputSpec | None, default: float) -> tuple[float, float] | None:
    if q is None:
        return default, 0.0
    if q.distribution is None:
        return float(q.fixed_value if q.fixed_value is not None else 0.0), 0.0
    if q.distribution.kind == "NORMAL":
        return q.distribution.param("MEAN"), q.distribution.param("STD")
    return None


def _trig_moments(mu: float, s: float) -> dict[str, float]:
    """Моменти тригонометричних функцій нормальної величини θ ~ N(μ, s²) (рад)."""
    e = math.exp
    return {
        "sin": math.sin(mu) * e(-s * s / 2),
        "cos": math.cos(mu) * e(-s * s / 2),
        "sin2": 0.5 * (1 - math.cos(2 * mu) * e(-2 * s * s)),
        "cos2": 0.5 * (1 + math.cos(2 * mu) * e(-2 * s * s)),
        "sin4": 3 / 8 - 0.5 * math.cos(2 * mu) * e(-2 * s * s) + math.cos(4 * mu) * e(-8 * s * s) / 8,
        "sin_2th": math.sin(2 * mu) * e(-2 * s * s),
        "sin2_2th": 0.5 * (1 - math.cos(4 * mu) * e(-8 * s * s)),
    }


def m1_reference(
    model: TrajectoryModel, inputs: Sequence[InputSpec], correlations: Sequence[CorrelationSpec],
    settings: SimulationSettings,
) -> dict[Quantity, tuple[float, float]]:
    """Аналітичні середнє і σ вихідних величин M1 (SRS-FUN-45); порожньо, якщо виразу немає."""
    if model.code != "m1_vacuum" or settings.impact_height_m != 0.0 or correlations:
        return {}
    by_code = {q.code: q for q in inputs}
    defaults = {d.code: d.default for d in model.inputs}
    pv = _normal_or_fixed(by_code.get("v0"), defaults["v0"])
    pt = _normal_or_fixed(by_code.get("elevation"), defaults["elevation"])
    pa = _normal_or_fixed(by_code.get("azimuth"), defaults["azimuth"])
    if pv is None or pt is None or pa is None:
        return {}
    mv, sv = pv
    rad = math.pi / 180.0
    th = _trig_moments(pt[0] * rad, pt[1] * rad)
    az = _trig_moments(pa[0] * rad, pa[1] * rad)
    g = GRAVITY
    ev1, ev2 = mv, mv * mv + sv * sv
    ev4 = mv**4 + 6 * mv * mv * sv * sv + 3 * sv**4

    def pack(m1: float, m2: float) -> tuple[float, float]:
        return m1, math.sqrt(max(m2 - m1 * m1, 0.0))

    # R = v²·sin2θ/g; T = 2v·sinθ/g; H = v²·sin²θ/(2g); X = R·cos ψ; Z = R·sin ψ
    r1, r2 = ev2 * th["sin_2th"] / g, ev4 * th["sin2_2th"] / g**2
    return {
        Quantity.RANGE: pack(r1, r2),
        Quantity.TIME_OF_FLIGHT: pack(2 * ev1 * th["sin"] / g, 4 * ev2 * th["sin2"] / g**2),
        Quantity.MAX_HEIGHT: pack(ev2 * th["sin2"] / (2 * g), ev4 * th["sin4"] / (4 * g * g)),
        Quantity.IMPACT_X: pack(r1 * az["cos"], r2 * az["cos2"]),
        Quantity.IMPACT_Z: pack(r1 * az["sin"], r2 * az["sin2"]),
    }


def estimates(inputs: Sequence[InputSpec], distributions: Mapping[str, DistributionStrategy] | None = None
              ) -> FloatArray:
    return np.array([input_moments(q, distributions)[0] for q in sorted(inputs, key=lambda q: q.ordinal)])
