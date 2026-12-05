"""Міжнародна стандартна атмосфера ISA (ISO 2533:1975) для висот −2…47 км (SRS-FUN-03).

Шари задано за геопотенціальною висотою H: 0–11 км (градієнт −6,5 К/км), 11–20 км
(ізотермічний), 20–32 км (+1 К/км), 32–47 км (+2,8 К/км). Аргумент функцій — геометрична висота
h над рівнем моря; H = r₀·h / (r₀ + h), r₀ = 6 356 766 м. Нижче 0 м — формула тропосфери.
"""

from __future__ import annotations

import numpy as np

from mcunc.domain.types import FloatArray

G0 = 9.80665
R_AIR = 287.05287
GAMMA = 1.4
T0 = 288.15
P0 = 101_325.0
EARTH_RADIUS = 6_356_766.0

# (нижня межа шару, м; температура на межі, К; тиск на межі, Па; градієнт, К/м)
_LAYERS: list[tuple[float, float, float, float]] = []


def _build_layers() -> None:
    base_h, base_t, base_p = 0.0, T0, P0
    for top_h, lapse in ((11_000.0, -0.0065), (20_000.0, 0.0), (32_000.0, 0.001), (47_000.0, 0.0028)):
        _LAYERS.append((base_h, base_t, base_p, lapse))
        dh = top_h - base_h
        top_t = base_t + lapse * dh
        if lapse == 0.0:
            top_p = base_p * np.exp(-G0 * dh / (R_AIR * base_t))
        else:
            top_p = base_p * (top_t / base_t) ** (-G0 / (lapse * R_AIR))
        base_h, base_t, base_p = top_h, top_t, float(top_p)


_build_layers()


def geopotential(h: FloatArray) -> FloatArray:
    h = np.asarray(h, dtype=np.float64)
    return EARTH_RADIUS * h / (EARTH_RADIUS + h)


def temperature_pressure(h: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Температура (К) і тиск (Па) на геометричній висоті h (м) над рівнем моря."""
    h = np.clip(geopotential(h), -2_000.0, 47_000.0)
    t = np.empty_like(h)
    p = np.empty_like(h)
    for idx, (hb, tb, pb, lapse) in enumerate(_LAYERS):
        upper = _LAYERS[idx + 1][0] if idx + 1 < len(_LAYERS) else np.inf
        mask = (h < upper) & (h >= hb) if idx > 0 else h < upper
        if not np.any(mask):
            continue
        dh = h[mask] - hb
        if lapse == 0.0:
            t[mask] = tb
            p[mask] = pb * np.exp(-G0 * dh / (R_AIR * tb))
        else:
            tm = tb + lapse * dh
            t[mask] = tm
            p[mask] = pb * (tm / tb) ** (-G0 / (lapse * R_AIR))
    return t, p


def density(h: FloatArray) -> FloatArray:
    """Густина повітря ρ(h), кг/м³."""
    t, p = temperature_pressure(h)
    return p / (R_AIR * t)


def density_and_sound_speed(h: FloatArray) -> tuple[FloatArray, FloatArray]:
    t, p = temperature_pressure(h)
    return p / (R_AIR * t), np.sqrt(GAMMA * R_AIR * t)
