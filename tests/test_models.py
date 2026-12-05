"""VER-01: фізичні моделі та інтегрування (SRS-FUN-01…08, SRS-NFR-ACC-01, SRS-NFR-ACC-06)."""

from __future__ import annotations

import numpy as np
import pytest

from mcunc.domain import atmosphere
from mcunc.domain.integrators import hermite, hermite_root
from mcunc.domain.models import (
    CD_FACTORS,
    MACH_NODES,
    IsaWindModel,
    QuadraticDragModel,
    VacuumModel,
    assemble_model_inputs,
)
from mcunc.domain.types import IntegratorSettings, Quantity, SimulationSettings

GRID_V0 = np.linspace(50, 400, 8)
GRID_THETA = np.linspace(10, 80, 8)


def _grid() -> tuple[np.ndarray, np.ndarray]:
    v, t = np.meshgrid(GRID_V0, GRID_THETA)
    return v.ravel(), t.ravel()


def _m2_matrix(v0: np.ndarray, theta: np.ndarray, cd: float = 0.0) -> np.ndarray:
    m2 = QuadraticDragModel()
    x = np.tile(m2.defaults(), (v0.size, 1))
    x[:, 0], x[:, 1], x[:, 4] = v0, theta, cd
    return x


@pytest.mark.req("SRS-FUN-01")
def test_m1_analytic_solution(rk4: SimulationSettings) -> None:
    v0, theta = 100.0, 30.0
    out = VacuumModel().evaluate(np.array([[v0, theta, 0.0]]), rk4)
    g = 9.80665
    th = np.deg2rad(theta)
    assert out.values[Quantity.RANGE][0] == pytest.approx(v0**2 * np.sin(2 * th) / g, rel=1e-14)
    assert out.values[Quantity.TIME_OF_FLIGHT][0] == pytest.approx(2 * v0 * np.sin(th) / g, rel=1e-14)
    assert out.values[Quantity.MAX_HEIGHT][0] == pytest.approx((v0 * np.sin(th)) ** 2 / (2 * g), rel=1e-14)


@pytest.mark.req("SRS-NFR-ACC-01")
@pytest.mark.req("SRS-FUN-06")
@pytest.mark.req("SRS-FUN-08")
def test_rk4_range_error_against_m1_on_grid(rk4: SimulationSettings) -> None:
    """Відносна похибка дальності RK4 (h = 0,05 с) ≤ 10⁻⁴ на сітці v0 × кут."""
    v0, theta = _grid()
    exact = VacuumModel().evaluate(np.column_stack([v0, theta, np.zeros_like(v0)]), rk4)
    approx = QuadraticDragModel().evaluate(_m2_matrix(v0, theta), rk4)
    for q in (Quantity.RANGE, Quantity.TIME_OF_FLIGHT, Quantity.MAX_HEIGHT):
        rel = np.abs(approx.values[q] - exact.values[q]) / exact.values[q]
        assert rel.max() <= 1e-4
    assert np.abs(approx.values[Quantity.RANGE] / exact.values[Quantity.RANGE] - 1).max() < 1e-12


@pytest.mark.req("SRS-FUN-07")
def test_dopri5_adaptive_matches_analytic() -> None:
    settings = SimulationSettings(IntegratorSettings("DOPRI5", rtol=1e-9, atol=1e-9), 0.0, 100_000)
    v0, theta = _grid()
    exact = VacuumModel().evaluate(np.column_stack([v0, theta, np.zeros_like(v0)]), settings)
    approx = QuadraticDragModel().evaluate(_m2_matrix(v0, theta), settings)
    rel = np.abs(approx.values[Quantity.RANGE] - exact.values[Quantity.RANGE]) / exact.values[Quantity.RANGE]
    assert rel.max() < 1e-8


@pytest.mark.req("SRS-FUN-07")
def test_dopri5_agrees_with_rk4_for_drag(rk4: SimulationSettings) -> None:
    x = _m2_matrix(np.array([200.0, 300.0]), np.array([30.0, 60.0]), cd=0.3)
    fine = SimulationSettings(IntegratorSettings("RK4", step_s=0.005), 0.0, 1_000_000)
    ref = QuadraticDragModel().evaluate(x, fine).values[Quantity.RANGE]
    dp = QuadraticDragModel().evaluate(x, SimulationSettings(IntegratorSettings("DOPRI5", rtol=1e-8, atol=1e-8)))
    assert np.allclose(dp.values[Quantity.RANGE], ref, rtol=1e-6)


@pytest.mark.req("SRS-FUN-02")
def test_m2_drag_reduces_range_and_wind_deflects(rk4: SimulationSettings) -> None:
    m2 = QuadraticDragModel()
    base = _m2_matrix(np.array([250.0]), np.array([45.0]), cd=0.25)
    vac = m2.evaluate(_m2_matrix(np.array([250.0]), np.array([45.0])), rk4).values[Quantity.RANGE][0]
    drag = m2.evaluate(base, rk4)
    assert drag.values[Quantity.RANGE][0] < 0.5 * vac
    windy = base.copy()
    windy[0, 7] = 5.0  # wind_z
    out = m2.evaluate(windy, rk4)
    assert out.values[Quantity.IMPACT_Z][0] > 1.0
    tail = base.copy()
    tail[0, 6] = 10.0  # попутний вітер
    assert m2.evaluate(tail, rk4).values[Quantity.RANGE][0] > drag.values[Quantity.RANGE][0]


@pytest.mark.req("SRS-NFR-ACC-06")
@pytest.mark.req("SRS-FUN-03")
@pytest.mark.parametrize(("h_km", "rho_table"), [(0, 1.2250), (5, 0.73612), (10, 0.41351), (11, 0.36480),
                                                  (15, 0.19476), (20, 0.08891)])
def test_isa_density_against_table(h_km: float, rho_table: float) -> None:
    """Табличні значення ISA / U.S. Standard Atmosphere 1976 за геометричною висотою."""
    rho = atmosphere.density(np.array([h_km * 1000.0]))[0]
    assert abs(rho - rho_table) / rho_table <= 1e-3


@pytest.mark.req("SRS-FUN-04")
def test_m3_cd_mach_table_interpolation() -> None:
    assert np.interp(1.075, MACH_NODES, CD_FACTORS) == pytest.approx((2.15 + 2.20) / 2)
    assert np.interp(10.0, MACH_NODES, CD_FACTORS) == CD_FACTORS[-1]


@pytest.mark.req("SRS-FUN-03")
@pytest.mark.req("SRS-FUN-05")
def test_m3_isa_and_wind_profile(rk4: SimulationSettings) -> None:
    m3 = IsaWindModel()
    x = np.tile(m3.defaults(), (3, 1))
    x[:, 0] = 300.0
    x[1, 7] = 5.0  # бічний вітер на 10 м
    x[2, 8] = 3000.0  # старт на висоті 3 км: менша густина -> більша дальність
    out = m3.evaluate(x, rk4)
    r = out.values[Quantity.RANGE]
    assert out.values[Quantity.IMPACT_Z][1] > 0
    assert r[2] > r[0]


@pytest.mark.req("SRS-FUN-08")
def test_hermite_root_three_newton_iterations() -> None:
    # y(α) — кубічний поліном Ерміта; корінь має бути точним
    y0, y1, m0, m1 = np.array([1.0]), np.array([-0.5]), np.array([-0.2]), np.array([-2.0])
    a = hermite_root(y0, m0, y1, m1, 0.0)
    assert abs(hermite(y0, m0, y1, m1, a)[0]) < 1e-9


@pytest.mark.req("SRS-FUN-08")
def test_impact_plane_height(rk4: SimulationSettings) -> None:
    settings = SimulationSettings(rk4.integrator, impact_height_m=100.0, max_steps=100_000)
    exact = VacuumModel().evaluate(np.array([[200.0, 45.0, 0.0]]), settings)
    approx = QuadraticDragModel().evaluate(_m2_matrix(np.array([200.0]), np.array([45.0])), settings)
    assert approx.values[Quantity.TIME_OF_FLIGHT][0] == pytest.approx(exact.values[Quantity.TIME_OF_FLIGHT][0],
                                                                      rel=1e-10)


@pytest.mark.req("SRS-FUN-27")
def test_negative_elevation_and_unreachable_plane(rk4: SimulationSettings) -> None:
    """EC-09: θ ≤ 0 → R = 0, T = 0; EC-08: площина вище вершини → невдача."""
    out = QuadraticDragModel().evaluate(_m2_matrix(np.array([100.0, 100.0]), np.array([-5.0, 0.0])), rk4)
    assert np.all(out.values[Quantity.RANGE] == 0.0) and np.all(out.values[Quantity.TIME_OF_FLIGHT] == 0.0)
    high = SimulationSettings(rk4.integrator, impact_height_m=1e6, max_steps=100_000)
    out = QuadraticDragModel().evaluate(_m2_matrix(np.array([100.0]), np.array([45.0])), high)
    assert out.failed[0] and np.isnan(out.values[Quantity.RANGE][0])


@pytest.mark.req("SRS-FUN-27")
def test_step_limit_and_nonfinite_state_mark_failed(rk4: SimulationSettings) -> None:
    limited = SimulationSettings(rk4.integrator, 0.0, max_steps=100)
    out = QuadraticDragModel().evaluate(_m2_matrix(np.array([300.0]), np.array([45.0])), limited)
    assert out.failed[0]
    x = _m2_matrix(np.array([300.0, 300.0]), np.array([45.0, 45.0]), cd=0.25)
    x[1, 3] = 0.0  # маса 0 -> нечисловий стан
    out = QuadraticDragModel().evaluate(x, rk4)
    assert out.failed.tolist() == [False, True]
    assert np.isnan(out.values[Quantity.RANGE][1])


@pytest.mark.req("SRS-FUN-54")
def test_trajectory_sampling_ends_at_impact(rk4: SimulationSettings) -> None:
    m2 = QuadraticDragModel()
    x = _m2_matrix(np.array([150.0, 200.0]), np.array([30.0, 60.0]), cd=0.2)
    out = m2.evaluate(x, rk4)
    trajs = m2.trajectories(x, rk4, 0.5, 100_000)
    for j, t in enumerate(trajs):
        assert t.points[0, 0] == 0.0
        assert t.points[-1, 0] == pytest.approx(out.values[Quantity.TIME_OF_FLIGHT][j], rel=1e-12)
        assert t.points[-1, 1] == pytest.approx(out.values[Quantity.IMPACT_X][j], rel=1e-12)
        assert np.all(np.diff(t.points[:, 0]) > 0)


def test_assemble_inputs_uses_defaults() -> None:
    m2 = QuadraticDragModel()
    x = assemble_model_inputs(m2, ["v0", "cd"], np.array([[123.0, 0.4]]))
    assert x[0, 0] == 123.0 and x[0, 4] == 0.4 and x[0, 8] == 1.225
