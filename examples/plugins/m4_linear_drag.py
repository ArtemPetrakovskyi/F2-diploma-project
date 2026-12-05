"""Приклад плагіна моделі (SRS-FUN-09, SRS-NFR-EXT-01): лінійний (стоксів) опір повітря.

dv/dt = −(b/m)·(v − w) − g·ŷ, де b — коефіцієнт лінійного опору, кг/с.

Підключення без змін ядра:
    mcunc plugin trust examples/plugins/m4_linear_drag.py
    mcunc --plugins-dir examples/plugins info
"""

from __future__ import annotations

import numpy as np

from mcunc.domain.integrators import GRAVITY, initial_state
from mcunc.domain.models import InputDescriptor, OdeTrajectoryModel


class LinearDragModel(OdeTrajectoryModel):
    plugin_kind = "model"
    code = "m4_linear_drag"
    version = "1.0.0"
    description = "M4 (плагін). Лінійний опір повітря, сталий вітер"
    inputs = (
        InputDescriptor("v0", "m/s", "Початкова швидкість", 60.0),
        InputDescriptor("elevation", "deg", "Кут піднесення", 45.0),
        InputDescriptor("azimuth", "deg", "Азимут", 0.0),
        InputDescriptor("mass", "kg", "Маса тіла", 0.5),
        InputDescriptor("drag_b", "kg/s", "Коефіцієнт лінійного опору", 0.01),
        InputDescriptor("wind_x", "m/s", "Вітер уздовж x", 0.0),
        InputDescriptor("wind_z", "m/s", "Вітер уздовж z", 0.0),
    )

    def initial_conditions(self, x):
        s0 = initial_state(x[:, 0], x[:, 1], x[:, 2])
        return s0, {"k": x[:, 4] / x[:, 3], "wx": x[:, 5].copy(), "wz": x[:, 6].copy()}

    def rhs(self, s, p):
        out = np.empty_like(s)
        out[0:3] = s[3:6]
        out[3] = -p["k"] * (s[3] - p["wx"])
        out[4] = -p["k"] * s[4] - GRAVITY
        out[5] = -p["k"] * (s[5] - p["wz"])
        return out


MCUNC_PLUGINS = [LinearDragModel()]
