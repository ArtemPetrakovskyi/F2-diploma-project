"""OdeIntegrators: пакетне інтегрування з подією падіння (алгоритм A2, SRS-FUN-06…08, SRS-FUN-27).

Стан пакета зберігається як масив ``6 x n`` (x, y, z, v_x, v_y, v_z) — рядки суцільні в пам'яті,
тож векторизовані операції NumPy виконуються над неперервними блоками. Завершені траєкторії
вилучаються з активної множини (компакція), тому вартість кроку пропорційна кількості
траєкторій, що ще летять.

Точка й час падіння визначаються коренем кубічного полінома Ерміта за (y, v_y) на останньому
кроці з уточненням трьома ітераціями Ньютона; координати x, z — тими самими поліномами за
(x, v_x) і (z, v_z). Максимальна висота уточнюється в точці v_y = 0 того самого полінома.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from mcunc.domain.errors import McuncError, StatusCode
from mcunc.domain.types import FloatArray, SimulationSettings

Params = Mapping[str, FloatArray]
Rhs = Callable[[FloatArray, Params], FloatArray]

DOPRI_H0 = 0.01
DOPRI_H_MIN = 1e-10
DOPRI_H_MAX = 2.0

# Таблиця Бутчера Dormand–Prince 5(4)
_A = (
    (),
    (1 / 5,),
    (3 / 40, 9 / 40),
    (44 / 45, -56 / 15, 32 / 9),
    (19372 / 6561, -25360 / 2187, 64448 / 6561, -212 / 729),
    (9017 / 3168, -355 / 33, 46732 / 5247, 49 / 176, -5103 / 18656),
)
_B = (35 / 384, 0.0, 500 / 1113, 125 / 192, -2187 / 6784, 11 / 84)
_E = (
    35 / 384 - 5179 / 57600,
    0.0,
    500 / 1113 - 7571 / 16695,
    125 / 192 - 393 / 640,
    -2187 / 6784 + 92097 / 339200,
    11 / 84 - 187 / 2100,
    -1 / 40,
)


@dataclass
class IntegrationResult:
    """Вихідні величини пакета; NaN і ``failed = True`` для невдалих траєкторій (EC-07, EC-08)."""

    range_m: FloatArray
    time_s: FloatArray
    max_height_m: FloatArray
    impact_x_m: FloatArray
    impact_z_m: FloatArray
    failed: NDArray[np.bool_]
    samples: dict[str, FloatArray] | None = None

    @classmethod
    def empty(cls, m: int) -> IntegrationResult:
        nan = np.full(m, np.nan)
        return cls(nan.copy(), nan.copy(), nan.copy(), nan.copy(), nan.copy(), np.zeros(m, dtype=bool))


class BundleTooLargeError(McuncError):
    def __init__(self, limit: int) -> None:
        super().__init__(
            StatusCode.RESOURCE_EXHAUSTED,
            "BUNDLE_TOO_LARGE",
            f"trajectory bundle exceeds {limit} points; reduce sample indices or increase time_step_s",
        )


def hermite(p0: FloatArray, m0: FloatArray, p1: FloatArray, m1: FloatArray, a: FloatArray) -> FloatArray:
    """Кубічний поліном Ерміта на [0; 1]; m0, m1 — похідні, помножені на крок h."""
    a2 = a * a
    a3 = a2 * a
    return (2 * a3 - 3 * a2 + 1) * p0 + (a3 - 2 * a2 + a) * m0 + (-2 * a3 + 3 * a2) * p1 + (a3 - a2) * m1


def _hermite_d1(p0: FloatArray, m0: FloatArray, p1: FloatArray, m1: FloatArray, a: FloatArray) -> FloatArray:
    a2 = a * a
    return (6 * a2 - 6 * a) * p0 + (3 * a2 - 4 * a + 1) * m0 + (-6 * a2 + 6 * a) * p1 + (3 * a2 - 2 * a) * m1


def _hermite_d2(p0: FloatArray, m0: FloatArray, p1: FloatArray, m1: FloatArray, a: FloatArray) -> FloatArray:
    return (12 * a - 6) * p0 + (6 * a - 4) * m0 + (-12 * a + 6) * p1 + (6 * a - 2) * m1


def hermite_root(y0: FloatArray, my0: FloatArray, y1: FloatArray, my1: FloatArray, level: float) -> FloatArray:
    """Корінь p(α) = level на [0; 1]: старт α₀ = (y0 − level)/(y0 − y1), 3 ітерації Ньютона."""
    alpha = np.clip((y0 - level) / (y0 - y1), 0.0, 1.0)
    for _ in range(3):
        value = hermite(y0, my0, y1, my1, alpha) - level
        slope = _hermite_d1(y0, my0, y1, my1, alpha)
        ok = np.abs(slope) > 1e-300
        step = np.divide(value, slope, out=np.zeros_like(value), where=ok)
        alpha = np.clip(alpha - step, 0.0, 1.0)
    return alpha


def _hermite_apex(y0: FloatArray, my0: FloatArray, y1: FloatArray, my1: FloatArray) -> FloatArray:
    """Максимум p(α) при зміні знака v_y з «+» на «−» усередині кроку."""
    alpha = np.clip(my0 / (my0 - my1), 0.0, 1.0)
    for _ in range(3):
        d1 = _hermite_d1(y0, my0, y1, my1, alpha)
        d2 = _hermite_d2(y0, my0, y1, my1, alpha)
        ok = np.abs(d2) > 1e-300
        alpha = np.clip(alpha - np.divide(d1, d2, out=np.zeros_like(d1), where=ok), 0.0, 1.0)
    return np.maximum(hermite(y0, my0, y1, my1, alpha), np.maximum(y0, y1))


def rk4_step(rhs: Rhs, s: FloatArray, p: Params, h: float) -> FloatArray:
    k1 = rhs(s, p)
    k2 = rhs(s + (0.5 * h) * k1, p)
    k3 = rhs(s + (0.5 * h) * k2, p)
    k4 = rhs(s + h * k3, p)
    return s + (h / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)


def dopri5_step(
    rhs: Rhs, s: FloatArray, p: Params, h: FloatArray, k1: FloatArray, rtol: float, atol: float
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Крок Dormand–Prince 5(4); повертає (y1, f(y1), нормована похибка) для кожної траєкторії."""
    ks = [k1]
    for row in _A[1:]:
        acc = s.copy()
        for coef, k in zip(row, ks, strict=False):
            if coef != 0.0:
                acc += (h * coef) * k
        ks.append(rhs(acc, p))
    y1 = s.copy()
    for coef, k in zip(_B, ks, strict=True):
        if coef != 0.0:
            y1 += (h * coef) * k
    k7 = rhs(y1, p)
    ks.append(k7)
    err_vec = np.zeros_like(s)
    for coef, k in zip(_E, ks, strict=True):
        if coef != 0.0:
            err_vec += (h * coef) * k
    scale = atol + rtol * np.maximum(np.abs(s), np.abs(y1))
    err = np.sqrt(np.mean((err_vec / scale) ** 2, axis=0))
    return y1, k7, err


@dataclass
class _Sampler:
    """Дискретизація траєкторій із кроком dt (GetTrajectoryBundle, SRS-FUN-54)."""

    dt: float
    max_points: int
    parts: list[tuple[NDArray[np.int64], FloatArray, FloatArray, FloatArray, FloatArray]] = field(default_factory=list)
    count: int = 0

    def add(self, idx: NDArray[np.int64], t: FloatArray, x: FloatArray, y: FloatArray, z: FloatArray) -> None:
        if idx.size == 0:
            return
        self.count += int(idx.size)
        if self.count > self.max_points:
            raise BundleTooLargeError(self.max_points)
        self.parts.append((idx, t, x, y, z))

    def step(
        self, idx: NDArray[np.int64], t0: FloatArray, h: FloatArray, s0: FloatArray, s1: FloatArray,
        alpha_end: FloatArray, strict_end: NDArray[np.bool_],
    ) -> None:
        if idx.size == 0:
            return
        dt = self.dt
        t_end = t0 + h * alpha_end
        k_start = np.floor(t0 / dt + 1e-9).astype(np.int64) + 1
        k_end_incl = np.floor(t_end / dt + 1e-9).astype(np.int64)
        k_end_strict = np.ceil(t_end / dt - 1e-9).astype(np.int64) - 1
        k_end = np.where(strict_end, k_end_strict, k_end_incl)
        count = np.maximum(k_end - k_start + 1, 0)
        total = int(count.sum())
        if total == 0:
            return
        rows = np.repeat(np.arange(idx.size), count)
        offsets = np.arange(total) - np.repeat(np.cumsum(count) - count, count)
        ts = (k_start[rows] + offsets) * dt
        a = (ts - t0[rows]) / h[rows]
        hr = h[rows]
        pos = [hermite(s0[c, rows], hr * s0[c + 3, rows], s1[c, rows], hr * s1[c + 3, rows], a) for c in range(3)]
        self.add(idx[rows], ts, pos[0], pos[1], pos[2])

    def collect(self) -> dict[str, FloatArray]:
        if not self.parts:
            empty = np.empty(0)
            return {"index": empty.astype(np.int64), "t": empty, "x": empty, "y": empty, "z": empty}
        idx = np.concatenate([p[0] for p in self.parts])
        cols = [np.concatenate([p[c] for p in self.parts]) for c in range(1, 5)]
        order = np.lexsort((cols[0], idx))
        return {"index": idx[order], "t": cols[0][order], "x": cols[1][order], "y": cols[2][order],
                "z": cols[3][order]}


def integrate(
    rhs: Rhs,
    s0: FloatArray,
    params: Params,
    settings: SimulationSettings,
    *,
    sample_dt: float | None = None,
    max_points: int = 0,
) -> IntegrationResult:
    """Алгоритм A2 для m траєкторій; s0 має форму 6 x m."""
    integ = settings.integrator
    if integ.method == "RK4":
        if integ.step_s is None:
            raise ValueError("RK4 requires step_s")
        return _integrate(rhs, s0, params, settings, float(integ.step_s), None, sample_dt, max_points)
    if integ.method == "DOPRI5":
        if integ.rtol is None or integ.atol is None:
            raise ValueError("DOPRI5 requires rtol and atol")
        return _integrate(rhs, s0, params, settings, None, (float(integ.rtol), float(integ.atol)),
                          sample_dt, max_points)
    raise ValueError(f"unknown integrator {integ.method}")


@dataclass
class _Front:
    """Активні траєкторії циклу A2: стовпці стану, час, крок, поточний максимум висоти, параметри."""

    active: NDArray[np.int64]
    s: FloatArray
    t: FloatArray
    h: FloatArray
    hmax: FloatArray
    p: dict[str, FloatArray]
    k1: FloatArray | None

    def advance(self, st: _Step) -> None:
        """Прийняті кроки зсувають стан і час; для DOPRI5 оновлюється FSAL-похідна k1."""
        self.s = np.where(st.accept, st.s1, self.s)
        self.t = np.where(st.accept, self.t + self.h, self.t)
        if st.k_next is not None and self.k1 is not None:
            self.k1 = np.where(st.accept, st.k_next, self.k1)
        self.h = st.h_next

    def drop(self, done: NDArray[np.bool_]) -> None:
        """Компакція: завершені траєкторії вилучаються з активної множини."""
        if not done.any():
            return
        keep = ~done
        self.active = self.active[keep]
        self.s = self.s[:, keep]
        self.t = self.t[keep]
        self.h = self.h[keep]
        self.hmax = self.hmax[keep]
        self.p = {k: v[keep] for k, v in self.p.items()}
        if self.k1 is not None:
            self.k1 = self.k1[:, keep]


@dataclass
class _Step:
    """Пробний крок: новий стан, ознаки прийняття і відмови, наступний крок і FSAL-похідна."""

    s1: FloatArray
    accept: NDArray[np.bool_]
    fail: NDArray[np.bool_]
    h_next: FloatArray
    k_next: FloatArray | None


def _try_step(rhs: Rhs, front: _Front, tol: tuple[float, float] | None) -> _Step:
    if tol is None:
        s1 = rk4_step(rhs, front.s, front.p, float(front.h[0]) if front.h.size else 0.0)
        finite = np.isfinite(s1).all(axis=0)
        return _Step(s1, finite, ~finite, front.h, None)
    assert front.k1 is not None
    s1, k7, err = dopri5_step(rhs, front.s, front.p, front.h, front.k1, tol[0], tol[1])
    finite = np.isfinite(s1).all(axis=0) & np.isfinite(err)
    accept = finite & (err <= 1.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        fac = np.where(err > 0, 0.9 * np.power(err, -0.2), 5.0)
    fac = np.where(finite, np.clip(fac, 0.2, 5.0), 0.2)
    h_next = np.minimum(front.h * fac, DOPRI_H_MAX)
    return _Step(s1, accept, ~accept & (h_next < DOPRI_H_MIN), h_next, k7)


def _update_apex(front: _Front, st: _Step) -> None:
    """Максимальна висота з уточненням вершини поліномом Ерміта на кроці, де v_y змінює знак."""
    s, s1, h = front.s, st.s1, front.h
    front.hmax = np.where(st.accept, np.maximum(front.hmax, s1[1]), front.hmax)
    apex = st.accept & (s[4] > 0) & (s1[4] <= 0)
    if apex.any():
        hh = h[apex]
        refined = _hermite_apex(s[1, apex], hh * s[4, apex], s1[1, apex], hh * s1[4, apex])
        front.hmax[apex] = np.maximum(front.hmax[apex], refined)


def _record_impacts(
    res: IntegrationResult, front: _Front, st: _Step, cross: NDArray[np.bool_], y_imp: float, sampler: _Sampler | None
) -> FloatArray:
    """Точка, час і максимальна висота для траєкторій, що перетнули площину падіння на цьому кроці.

    Повертає частку кроку α ∈ (0, 1] до кінця руху кожної активної траєкторії (1 — без падіння).
    """
    alpha_end = np.ones(front.active.size)
    if not cross.any():
        return alpha_end
    s, s1, hc = front.s[:, cross], st.s1[:, cross], front.h[cross]
    a = hermite_root(s[1], hc * s[4], s1[1], hc * s1[4], y_imp)
    alpha_end[cross] = a
    xi = hermite(s[0], hc * s[3], s1[0], hc * s1[3], a)
    zi = hermite(s[2], hc * s[5], s1[2], hc * s1[5], a)
    gidx = front.active[cross]
    t_cross = front.t[cross]
    res.impact_x_m[gidx] = xi
    res.impact_z_m[gidx] = zi
    res.range_m[gidx] = np.sqrt(xi * xi + zi * zi)
    res.time_s[gidx] = t_cross + a * hc
    res.max_height_m[gidx] = front.hmax[cross]
    if sampler is not None:
        sampler.step(gidx, t_cross, hc, s, s1, a, np.ones(gidx.size, dtype=bool))
        sampler.add(gidx, t_cross + a * hc, xi, np.full(gidx.size, y_imp), zi)
    return alpha_end


def _finalize(res: IntegrationResult, unfinished: NDArray[np.int64], sampler: _Sampler | None) -> IntegrationResult:
    if unfinished.size:
        res.failed[unfinished] = True  # ліміт кроків (EC-08)
    if res.failed.any():
        for arr in (res.range_m, res.time_s, res.max_height_m, res.impact_x_m, res.impact_z_m):
            arr[res.failed] = np.nan
    if sampler is not None:
        res.samples = sampler.collect()
    return res


def _integrate(
    rhs: Rhs,
    s0: FloatArray,
    params: Params,
    settings: SimulationSettings,
    step: float | None,
    tol: tuple[float, float] | None,
    sample_dt: float | None,
    max_points: int,
) -> IntegrationResult:
    m = s0.shape[1]
    res = IntegrationResult.empty(m)
    y_imp = float(settings.impact_height_m)
    s = np.array(s0, dtype=np.float64, copy=True)
    p = {k: np.asarray(v, dtype=np.float64) for k, v in params.items()}
    front = _Front(np.arange(m, dtype=np.int64), s, np.zeros(m), np.full(m, DOPRI_H0 if tol else float(step or 0.0)),
                   s[1].copy(), p, rhs(s, p) if tol else None)
    sampler = _Sampler(sample_dt, max_points) if sample_dt else None
    if sampler is not None:
        sampler.add(front.active.copy(), np.zeros(m), s[0].copy(), s[1].copy(), s[2].copy())
    steps = 0
    while front.active.size and steps < settings.max_steps:
        st = _try_step(rhs, front, tol)
        _update_apex(front, st)
        y0, y1 = front.s[1], st.s1[1]
        cross = st.accept & (y0 >= y_imp) & (y1 < y_imp)
        # Тіло нижче площини падіння рухається вниз: площини не досягне (EC-08, рання ознака)
        sink = st.accept & ~cross & (y1 < y_imp) & (st.s1[4] <= 0)
        alpha_end = _record_impacts(res, front, st, cross, y_imp, sampler)
        if sampler is not None:
            mv = st.accept & ~cross
            sampler.step(front.active[mv], front.t[mv], front.h[mv], front.s[:, mv], st.s1[:, mv], alpha_end[mv],
                         np.zeros(int(mv.sum()), dtype=bool))
        fail_now = st.fail | sink
        res.failed[front.active[fail_now]] = True
        front.advance(st)
        front.drop(cross | fail_now)
        steps += 1
    return _finalize(res, front.active, sampler)


def initial_state(v0: FloatArray, elevation_deg: FloatArray, azimuth_deg: FloatArray) -> FloatArray:
    """Початковий стан 6 x m: старт з початку координат; азимут відхиляє швидкість у бік +z."""
    theta = np.deg2rad(elevation_deg)
    psi = np.deg2rad(azimuth_deg)
    vh = v0 * np.cos(theta)
    s = np.zeros((6, np.shape(v0)[0]))
    s[3] = vh * np.cos(psi)
    s[4] = v0 * np.sin(theta)
    s[5] = vh * np.sin(psi)
    return s


GRAVITY = 9.80665
PI = math.pi
