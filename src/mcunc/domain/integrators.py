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


def _integrate(  # noqa: C901 - один цикл алгоритму A2 зі спільною обробкою подій для RK4 і DOPRI5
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
    active: NDArray[np.int64] = np.arange(m, dtype=np.int64)
    s = np.array(s0, dtype=np.float64, copy=True)
    p = {k: np.asarray(v, dtype=np.float64) for k, v in params.items()}
    hmax = s[1].copy()
    t = np.zeros(m)
    adaptive = tol is not None
    h = np.full(m, DOPRI_H0 if adaptive else float(step or 0.0))
    k1 = rhs(s, p) if adaptive else None
    sampler = _Sampler(sample_dt, max_points) if sample_dt else None
    if sampler is not None:
        sampler.add(active.copy(), np.zeros(m), s[0].copy(), s[1].copy(), s[2].copy())

    steps = 0
    while active.size and steps < settings.max_steps:
        if tol is None:
            s1 = rk4_step(rhs, s, p, float(h[0]) if h.size else 0.0)
            finite = np.isfinite(s1).all(axis=0)
            accept = finite
            too_small = np.zeros(active.size, dtype=bool)
            h_next = h
            k_next = None
        else:
            assert k1 is not None
            s1, k7, err = dopri5_step(rhs, s, p, h, k1, tol[0], tol[1])
            finite = np.isfinite(s1).all(axis=0) & np.isfinite(err)
            accept = finite & (err <= 1.0)
            with np.errstate(divide="ignore", invalid="ignore"):
                fac = np.where(err > 0, 0.9 * np.power(err, -0.2), 5.0)
            fac = np.where(finite, np.clip(fac, 0.2, 5.0), 0.2)
            h_next = np.minimum(h * fac, DOPRI_H_MAX)
            too_small = ~accept & (h_next < DOPRI_H_MIN)
            k_next = k7

        y0, y1 = s[1], s1[1]
        vy0, vy1 = s[4], s1[4]
        # Максимальна висота (з уточненням вершини поліномом Ерміта)
        hmax = np.where(accept, np.maximum(hmax, y1), hmax)
        apex = accept & (vy0 > 0) & (vy1 <= 0)
        if apex.any():
            hh = h[apex]
            hmax[apex] = np.maximum(
                hmax[apex], _hermite_apex(y0[apex], hh * vy0[apex], y1[apex], hh * vy1[apex])
            )
        cross = accept & (y0 >= y_imp) & (y1 < y_imp)
        # Тіло нижче площини падіння рухається вниз: площини не досягне (EC-08, рання ознака)
        sink = accept & ~cross & (y1 < y_imp) & (vy1 <= 0)
        nonfinite_fail = ~finite if tol is None else too_small
        alpha_end = np.ones(active.size)
        if cross.any():
            hc = h[cross]
            a = hermite_root(y0[cross], hc * vy0[cross], y1[cross], hc * vy1[cross], y_imp)
            alpha_end[cross] = a
            xi = hermite(s[0, cross], hc * s[3, cross], s1[0, cross], hc * s1[3, cross], a)
            zi = hermite(s[2, cross], hc * s[5, cross], s1[2, cross], hc * s1[5, cross], a)
            gidx = active[cross]
            res.impact_x_m[gidx] = xi
            res.impact_z_m[gidx] = zi
            res.range_m[gidx] = np.sqrt(xi * xi + zi * zi)
            res.time_s[gidx] = t[cross] + a * hc
            res.max_height_m[gidx] = hmax[cross]
            if sampler is not None:
                sampler.step(gidx, t[cross], hc, s[:, cross], s1[:, cross], a, np.ones(gidx.size, dtype=bool))
                sampler.add(gidx, t[cross] + a * hc, xi, np.full(gidx.size, y_imp), zi)
        if sampler is not None:
            moving = accept & ~cross
            sampler.step(active[moving], t[moving], h[moving], s[:, moving], s1[:, moving],
                         alpha_end[moving], np.zeros(int(moving.sum()), dtype=bool))
        fail_now = nonfinite_fail | sink
        if fail_now.any():
            res.failed[active[fail_now]] = True

        # Прийняті кроки
        s = np.where(accept, s1, s)
        t = np.where(accept, t + h, t)
        if k_next is not None and k1 is not None:
            k1 = np.where(accept, k_next, k1)
        h = h_next
        done = cross | fail_now
        if done.any():
            keep = ~done
            active = active[keep]
            s = s[:, keep]
            t = t[keep]
            h = h[keep]
            hmax = hmax[keep]
            p = {k: v[keep] for k, v in p.items()}
            if k1 is not None:
                k1 = k1[:, keep]
        steps += 1

    if active.size:
        res.failed[active] = True  # ліміт кроків (EC-08)
    if res.failed.any():
        for arr in (res.range_m, res.time_s, res.max_height_m, res.impact_x_m, res.impact_z_m):
            arr[res.failed] = np.nan
    if sampler is not None:
        res.samples = sampler.collect()
    return res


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
