"""VER-07, VER-08: чутливість і валідація проти GUM (SRS-FUN-39…45, SRS-NFR-ACC-02, SRS-NFR-ACC-04)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from conftest import example_config
from helpers import LINEAR_BODY, LINEAR_INPUTS, install_plugin, plugin_model_source, run_to_end, small_run, with_model

from mcunc.domain import gum, sensitivity
from mcunc.domain.distributions import SampleGenerator
from mcunc.domain.models import InputDescriptor, ModelOutputs, TrajectoryModel, VacuumModel
from mcunc.domain.seeds import AuxStream, aux_generator, chunk_generator
from mcunc.domain.types import (
    CorrelationSpec,
    DistributionSpec,
    InputSpec,
    IntegratorSettings,
    Quantity,
    SimulationSettings,
)
from mcunc.v1 import compute_engine_pb2 as pb

SETTINGS = SimulationSettings(IntegratorSettings("RK4", step_s=0.05))


class FunctionModel(TrajectoryModel):
    """Модель-функція для еталонних тестів: усі 5 вихідних величин дорівнюють f(x)."""

    code = "t_function"
    version = "1.0.0"

    def __init__(self, fn, d: int) -> None:  # type: ignore[no-untyped-def]
        self._fn = fn
        self.inputs = tuple(InputDescriptor(f"x{i + 1}", "1", "", 0.0) for i in range(d))

    def evaluate(self, x, settings):  # type: ignore[no-untyped-def]
        y = self._fn(x)
        return ModelOutputs({q: y.copy() for q in Quantity}, ~np.isfinite(y))

    def trajectories(self, x, settings, time_step_s, max_points):  # type: ignore[no-untyped-def]
        return []


def ishigami(x: np.ndarray, a: float = 7.0, b: float = 0.1) -> np.ndarray:
    return np.sin(x[:, 0]) + a * np.sin(x[:, 1]) ** 2 + b * x[:, 2] ** 4 * np.sin(x[:, 0])


def uniform_inputs(d: int, lo: float, hi: float) -> list[InputSpec]:
    return [InputSpec(i, f"x{i + 1}", "1", None, DistributionSpec("UNIFORM", (("LOWER", lo), ("UPPER", hi))))
            for i in range(d)]


@pytest.mark.req("SRS-FUN-39")
@pytest.mark.req("SRS-NFR-ACC-04")
def test_sobol_ishigami_n_2_15() -> None:
    a, b = 7.0, 0.1
    var = a**2 / 8 + b * math.pi**4 / 5 + b**2 * math.pi**8 / 18 + 0.5
    v1 = 0.5 * (1 + b * math.pi**4 / 5) ** 2
    v2 = a**2 / 8
    v13 = b**2 * math.pi**8 * (1 / 18 - 1 / 50)
    s1_exact = [v1 / var, v2 / var, 0.0]
    st_exact = [(v1 + v13) / var, v2 / var, v13 / var]
    model = FunctionModel(ishigami, 3)
    n = 2**15
    design = sensitivity.make_sobol_design(model, uniform_inputs(3, -math.pi, math.pi), n,
                                           aux_generator(1, AuxStream.SOBOL_DESIGN))
    assert design.total_rows == n * 5 == sensitivity.sobol_budget(15, 3)
    f = model.evaluate(design.rows(0, design.total_rows), SETTINGS).values[Quantity.RANGE]
    s1, st, ci1, _ = sensitivity.sobol_indices(f, n, 3, resamples=200, rng=np.random.default_rng(0))
    err = max(float(np.max(np.abs(s1 - s1_exact))), float(np.max(np.abs(st - st_exact))))
    print(f"ACC-04: max |S - S_exact| = {err:.2e} (S1 and ST, n = 2^15)")
    assert err <= 0.03
    assert ci1 is not None and np.all(ci1[0] <= s1 + 1e-12) and np.all(s1 <= ci1[1] + 1e-12)


@pytest.mark.req("SRS-FUN-39")
def test_sobol_indices_invariant_to_output_shift() -> None:
    """Регресія: для виходу з f̄ ≫ σ_f (дальність ~2.8 км) ДІ індексів не повинні розширюватися."""
    model = FunctionModel(ishigami, 3)
    n = 2**10
    design = sensitivity.make_sobol_design(model, uniform_inputs(3, -math.pi, math.pi), n,
                                           aux_generator(3, AuxStream.SOBOL_DESIGN))
    f = model.evaluate(design.rows(0, design.total_rows), SETTINGS).values[Quantity.RANGE]
    base = sensitivity.sobol_indices(f, n, 3, resamples=200, rng=np.random.default_rng(5))
    shifted = sensitivity.sobol_indices(f + 1e4, n, 3, resamples=200, rng=np.random.default_rng(5))
    for x, y in zip(base, shifted, strict=True):
        assert x is not None and y is not None
        np.testing.assert_allclose(y, x, rtol=0, atol=1e-6)
    ci1 = base[2]
    assert ci1 is not None and float(np.max(ci1[1] - ci1[0])) < 0.5


@pytest.mark.req("SRS-FUN-40")
def test_src_linear_model_matches_analytic() -> None:
    inputs = [InputSpec(0, "x1", "1", None, DistributionSpec("NORMAL", (("MEAN", 1.0), ("STD", 0.5)))),
              InputSpec(1, "x2", "1", None, DistributionSpec("NORMAL", (("MEAN", -2.0), ("STD", 0.3))))]
    x = SampleGenerator(inputs).sample(chunk_generator(9, 0), 1_000_000)
    y = 2 * x[:, 0] - 3 * x[:, 1]
    src = sensitivity.src_indices(x, y)
    # точна тотожність для вибіркових σ і збіг з аналітичними (популяційними) значеннями в межах 10^-3
    s1, s2, sy_hat = x[:, 0].std(ddof=1), x[:, 1].std(ddof=1), y.std(ddof=1)
    assert src == pytest.approx([2 * s1 / sy_hat, -3 * s2 / sy_hat], rel=1e-9)
    sy = math.sqrt((2 * 0.5) ** 2 + (3 * 0.3) ** 2)
    assert src == pytest.approx([2 * 0.5 / sy, -3 * 0.3 / sy], abs=1e-3)


@pytest.mark.req("SRS-FUN-41")
def test_oat_linear_effects() -> None:
    inputs = [InputSpec(0, "x1", "1", None, DistributionSpec("NORMAL", (("MEAN", 1.0), ("STD", 0.5)))),
              InputSpec(1, "x2", "1", 4.0, None),
              InputSpec(2, "x3", "1", None, DistributionSpec("UNIFORM", (("LOWER", 0.0), ("UPPER", 1.0))))]
    model = FunctionModel(lambda x: 2 * x[:, 0] + 10 * x[:, 1] - 3 * x[:, 2], 3)
    design = sensitivity.oat_design(model, inputs)
    assert design.shape == (1 + 2 * 2, 3)
    y = model.evaluate(design, SETTINGS).values[Quantity.RANGE]
    effects = sensitivity.oat_effects(y)
    assert effects[0] == pytest.approx(2 * 0.5, rel=1e-9)  # нормальний: квантилі Φ(±1) = μ ± σ
    assert effects[1] == pytest.approx(-3 * (0.8413447460685429 - 0.15865525393145707) / 2, rel=1e-9)


@pytest.mark.req("SRS-FUN-43")
@pytest.mark.req("SRS-FUN-44")
@pytest.mark.req("SRS-NFR-ACC-02")
def test_gum_vs_mc_linear_model_n_1e6() -> None:
    """δ = |u_MC − u_GUM| / u_MC ≤ 1 % для y = 2·x1 − 3·x2, r = 0,4, N = 10^6."""
    inputs = [InputSpec(0, "x1", "1", None, DistributionSpec("NORMAL", (("MEAN", 1.0), ("STD", 0.5)))),
              InputSpec(1, "x2", "1", None, DistributionSpec("NORMAL", (("MEAN", -2.0), ("STD", 0.3))))]
    corr = [CorrelationSpec(0, 1, 0.4)]
    from mcunc.domain.distributions import cholesky_for

    model = FunctionModel(lambda x: 2 * x[:, 0] - 3 * x[:, 1], 2)
    x = SampleGenerator(inputs, cholesky_for(inputs, corr)).sample(chunk_generator(2008, 0), 1_000_000)
    y = model.evaluate(x, SETTINGS).values[Quantity.RANGE]
    mean = dict.fromkeys(Quantity, float(y.mean()))
    std = dict.fromkeys(Quantity, float(y.std(ddof=1)))
    res = gum.validate_against_gum(model, inputs, corr, SETTINGS, mean, std)
    exact_u = math.sqrt((2 * 0.5) ** 2 + (3 * 0.3) ** 2 - 2 * 2 * 3 * 0.5 * 0.3 * 0.4)
    q = res.quantities[0]
    assert q.u_gum == pytest.approx(exact_u, rel=1e-9)
    assert q.rel_deviation is not None and q.rel_deviation <= 0.01
    assert res.model_evaluations == 2 * 2 + 1
    assert res.coefficients[Quantity.RANGE] == pytest.approx({0: 2.0, 1: -3.0}, rel=1e-9)


@pytest.mark.req("SRS-FUN-43")
def test_gum_step_respects_support_and_fixed_inputs() -> None:
    inputs = [InputSpec(0, "x1", "1", None, DistributionSpec("UNIFORM", (("LOWER", 0.0), ("UPPER", 1e-3)))),
              InputSpec(1, "x2", "1", 5.0, None)]
    model = FunctionModel(lambda x: np.where(x[:, 0] < 0, np.nan, np.sqrt(x[:, 0])) + x[:, 1], 2)
    res = gum.validate_against_gum(model, inputs, [], SETTINGS, dict.fromkeys(Quantity, 1.0),
                                   dict.fromkeys(Quantity, 0.0))
    assert res.quantities[0].rel_deviation is None and res.quantities[0].mean_shift is None  # u_MC = 0 (EC-12)
    assert set(res.coefficients[Quantity.RANGE]) == {0}  # стала величина виключена (EC-10)


@pytest.mark.req("SRS-FUN-43")
def test_derivative_failed() -> None:
    inputs = [InputSpec(0, "x1", "1", None, DistributionSpec("NORMAL", (("MEAN", 0.0), ("STD", 1.0))))]
    model = FunctionModel(lambda x: np.log(x[:, 0]), 1)
    with pytest.raises(gum.DerivativeFailedError):
        gum.validate_against_gum(model, inputs, [], SETTINGS, dict.fromkeys(Quantity, 0.0),
                                 dict.fromkeys(Quantity, 1.0))


@pytest.mark.req("SRS-FUN-45")
def test_m1_analytic_reference_matches_mc() -> None:
    inputs = [InputSpec(0, "v0", "m/s", None, DistributionSpec("NORMAL", (("MEAN", 120.0), ("STD", 3.0)))),
              InputSpec(1, "elevation", "deg", None, DistributionSpec("NORMAL", (("MEAN", 40.0), ("STD", 1.0)))),
              InputSpec(2, "azimuth", "deg", None, DistributionSpec("NORMAL", (("MEAN", 2.0), ("STD", 0.5))))]
    model = VacuumModel()
    x = SampleGenerator(inputs).sample(chunk_generator(1, 0), 400_000)
    out = model.evaluate(x, SETTINGS)
    ref = gum.m1_reference(model, inputs, [], SETTINGS)
    for q in Quantity:
        y = out.values[q]
        mean_ref, std_ref = ref[q]
        assert y.mean() == pytest.approx(mean_ref, rel=2e-3, abs=0.02)
        assert y.std() == pytest.approx(std_ref, rel=1e-2)


@pytest.mark.req("SRS-FUN-39")
@pytest.mark.req("SRS-FUN-41")
@pytest.mark.req("SRS-FUN-11")
def test_sobol_and_oat_runs_through_engine(make_engine, tmp_path) -> None:
    plugins = tmp_path / "plugins"
    install_plugin(plugins, "linear", plugin_model_source("t_linear", LINEAR_BODY))
    engine = make_engine(plugins_dir=str(plugins))
    exp = with_model(example_config()["experiment"], "t_linear", inputs=LINEAR_INPUTS)
    final, result = run_to_end(engine, exp, small_run(n_max=4096 * 4, chunk=4096, kind="RUN_KIND_SOBOL",
                                                      sobolLog2N=12, rootSeed="1",
                                                      analysis={"bootstrapResamples": 100}))
    assert final.status == pb.RUN_STATUS_SUCCEEDED and result is not None
    first = {s.input_code: s.value for s in result.sensitivity if s.method == pb.SENSITIVITY_METHOD_SOBOL_FIRST
             and s.quantity == 1}
    var = (2 * 0.5) ** 2 + (3 * 0.3) ** 2
    assert first["x1"] == pytest.approx(1.0 / var, abs=0.02)
    assert first["x2"] == pytest.approx(0.81 / var, abs=0.02)
    oat, oat_res = run_to_end(engine, exp, small_run(n_max=5, chunk=5, kind="RUN_KIND_OAT"))
    assert oat.status == pb.RUN_STATUS_SUCCEEDED and oat_res is not None
    effects = {s.input_code: s.value for s in oat_res.sensitivity if s.quantity == 1}
    assert effects == pytest.approx({"x1": 1.0, "x2": -0.9}, rel=1e-9)


@pytest.mark.req("SRS-FUN-44")
@pytest.mark.req("SRS-FUN-47")
def test_gum_results_persisted_with_run(make_engine) -> None:
    engine = make_engine()
    _, result = run_to_end(engine, example_config()["experiment"],
                           small_run(n_max=20_000, chunk=5_000, analysis={"validateAgainstGum": True}))
    assert result is not None and len(result.gum_validations) == 5
    for g in result.gum_validations:
        assert g.model_evaluations == 17 and g.rel_deviation < 0.05
    coeffs = [s for s in result.sensitivity if s.method == pb.SENSITIVITY_METHOD_GUM_COEFFICIENT]
    assert len(coeffs) == 5 * 8
    src = [s for s in result.sensitivity if s.method == pb.SENSITIVITY_METHOD_SRC]
    assert len(src) == 5 * 8
