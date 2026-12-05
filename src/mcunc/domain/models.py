"""TrajectoryModels: моделі M1, M2, M3 за єдиним інтерфейсом (SRS-FUN-01…05, Strategy).

Система координат: x — уздовж напрямку стрільби, y — вгору, z — праворуч; старт з (0, 0, 0).
Вхідні величини моделі мають коди і значення за замовчуванням; величини, не задані в
експерименті, беруться сталими зі значенням за замовчуванням.

Плагін моделі (SRS-FUN-09) реалізує той самий інтерфейс: атрибути ``plugin_kind = "model"``,
``code``, ``version``, ``inputs`` і методи ``evaluate`` та ``trajectories``; найпростіше —
успадкувати ``OdeTrajectoryModel`` і визначити ``initial_conditions`` та ``rhs``.
"""

from __future__ import annotations

import abc
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from mcunc.domain import atmosphere
from mcunc.domain.errors import invalid_argument
from mcunc.domain.integrators import (
    GRAVITY,
    BundleTooLargeError,
    IntegrationResult,
    Params,
    _Sampler,
    initial_state,
    integrate,
)
from mcunc.domain.types import FloatArray, Quantity, SimulationSettings

MODEL_PORT_METHODS = ("evaluate", "trajectories")


@dataclass(frozen=True)
class InputDescriptor:
    code: str
    unit: str
    description: str
    default: float


@dataclass
class ModelOutputs:
    values: dict[Quantity, FloatArray]
    failed: NDArray[np.bool_]

    @property
    def n_failed(self) -> int:
        return int(self.failed.sum())


@dataclass
class TrajectoryPoints:
    """Точки (t, x, y, z) однієї траєкторії."""

    points: FloatArray  # форма n x 4
    failed: bool


def outputs_from(res: IntegrationResult) -> ModelOutputs:
    return ModelOutputs(
        values={
            Quantity.RANGE: res.range_m,
            Quantity.TIME_OF_FLIGHT: res.time_s,
            Quantity.MAX_HEIGHT: res.max_height_m,
            Quantity.IMPACT_X: res.impact_x_m,
            Quantity.IMPACT_Z: res.impact_z_m,
        },
        failed=res.failed,
    )


class TrajectoryModel(abc.ABC):
    """Порт фізичної моделі. ``x`` — матриця m x d_model у порядку ``inputs``."""

    plugin_kind = "model"
    code: str = ""
    version: str = ""
    description: str = ""
    inputs: tuple[InputDescriptor, ...] = ()

    @abc.abstractmethod
    def evaluate(self, x: FloatArray, settings: SimulationSettings) -> ModelOutputs: ...

    @abc.abstractmethod
    def trajectories(
        self, x: FloatArray, settings: SimulationSettings, time_step_s: float, max_points: int
    ) -> list[TrajectoryPoints]: ...

    def input_index(self) -> dict[str, int]:
        return {d.code: i for i, d in enumerate(self.inputs)}

    def defaults(self) -> FloatArray:
        return np.array([d.default for d in self.inputs], dtype=np.float64)


def assemble_model_inputs(model: TrajectoryModel, codes: Sequence[str], x: FloatArray) -> FloatArray:
    """Матриця експерименту (стовпці в порядку ordinal) -> матриця в порядку входів моделі."""
    index = model.input_index()
    out = np.tile(model.defaults(), (x.shape[0], 1))
    for col, code in enumerate(codes):
        if code not in index:
            raise invalid_argument("experiment.inputs", f"model '{model.code}' has no input '{code}'",
                                   reason="UNKNOWN_MODEL_INPUT")
        out[:, index[code]] = x[:, col]
    return out


def check_input_codes(model: TrajectoryModel, codes: Sequence[str]) -> None:
    index = model.input_index()
    for pos, code in enumerate(codes):
        if code not in index:
            raise invalid_argument(
                f"experiment.inputs[{pos}].code",
                f"model '{model.code}' has no input '{code}'; allowed: {', '.join(index)}",
                reason="UNKNOWN_MODEL_INPUT",
            )


def _split_samples(samples: Mapping[str, FloatArray], m: int, failed: NDArray[np.bool_]) -> list[TrajectoryPoints]:
    idx = samples["index"]
    bounds = np.searchsorted(idx, np.arange(m + 1))
    pts = np.column_stack([samples["t"], samples["x"], samples["y"], samples["z"]])
    return [TrajectoryPoints(pts[bounds[j]:bounds[j + 1]], bool(failed[j])) for j in range(m)]


class OdeTrajectoryModel(TrajectoryModel):
    """Модель, задана системою ОДР руху; інтегрування — алгоритм A2."""

    @abc.abstractmethod
    def initial_conditions(self, x: FloatArray) -> tuple[FloatArray, Params]:
        """Початковий стан 6 x m і параметри правої частини (масиви довжини m)."""

    @abc.abstractmethod
    def rhs(self, s: FloatArray, p: Params) -> FloatArray:
        """Похідна стану 6 x n."""

    def evaluate(self, x: FloatArray, settings: SimulationSettings) -> ModelOutputs:
        s0, params = self.initial_conditions(x)
        with np.errstate(over="ignore", invalid="ignore"):
            return outputs_from(integrate(self.rhs, s0, params, settings))

    def trajectories(
        self, x: FloatArray, settings: SimulationSettings, time_step_s: float, max_points: int
    ) -> list[TrajectoryPoints]:
        s0, params = self.initial_conditions(x)
        with np.errstate(over="ignore", invalid="ignore"):
            res = integrate(self.rhs, s0, params, settings, sample_dt=time_step_s, max_points=max_points)
        assert res.samples is not None
        return _split_samples(res.samples, x.shape[0], res.failed)


_V0 = InputDescriptor("v0", "m/s", "Початкова швидкість", 250.0)
_ELEV = InputDescriptor("elevation", "deg", "Кут піднесення", 45.0)
_AZ = InputDescriptor("azimuth", "deg", "Азимут (відхилення в бік +z)", 0.0)
_MASS = InputDescriptor("mass", "kg", "Маса тіла", 1.0)
_CD = InputDescriptor("cd", "1", "Коефіцієнт опору C_d (M3: при M -> 0)", 0.25)
_DIAM = InputDescriptor("diameter", "m", "Діаметр (міделевий переріз)", 0.05)
_WX = InputDescriptor("wind_x", "m/s", "Складова вітру вздовж x", 0.0)
_WZ = InputDescriptor("wind_z", "m/s", "Складова вітру вздовж z", 0.0)


class VacuumModel(TrajectoryModel):
    """M1: рух у вакуумі в однорідному полі тяжіння, аналітичний розв'язок (SRS-FUN-01)."""

    code = "m1_vacuum"
    version = "1.0.0"
    description = "M1. Вакуум, однорідне поле тяжіння, аналітичний розв'язок"
    inputs = (_V0, _ELEV, _AZ)

    def _kinematics(self, x: FloatArray) -> tuple[FloatArray, FloatArray, FloatArray]:
        theta = np.deg2rad(x[:, 1])
        psi = np.deg2rad(x[:, 2])
        vh = x[:, 0] * np.cos(theta)
        return vh * np.cos(psi), x[:, 0] * np.sin(theta), vh * np.sin(psi)

    def evaluate(self, x: FloatArray, settings: SimulationSettings) -> ModelOutputs:
        vx, vy, vz = self._kinematics(x)
        g = GRAVITY
        y_imp = float(settings.impact_height_m)
        with np.errstate(invalid="ignore"):
            disc = vy * vy - 2.0 * g * y_imp
            t = (vy + np.sqrt(disc)) / g
        failed = ~np.isfinite(t) | (disc < 0) | (t < 0)
        failed |= ~(np.isfinite(vx) & np.isfinite(vz))
        t = np.where(failed, np.nan, t)
        xi, zi = vx * t, vz * t
        h = np.where(failed, np.nan, np.maximum(vy, 0.0) ** 2 / (2.0 * g))
        return ModelOutputs(
            values={
                Quantity.RANGE: np.sqrt(xi * xi + zi * zi),
                Quantity.TIME_OF_FLIGHT: t,
                Quantity.MAX_HEIGHT: h,
                Quantity.IMPACT_X: xi,
                Quantity.IMPACT_Z: zi,
            },
            failed=failed,
        )

    def trajectories(
        self, x: FloatArray, settings: SimulationSettings, time_step_s: float, max_points: int
    ) -> list[TrajectoryPoints]:
        out = self.evaluate(x, settings)
        vx, vy, vz = self._kinematics(x)
        sampler = _Sampler(time_step_s, max_points)
        result: list[TrajectoryPoints] = []
        for j in range(x.shape[0]):
            tof = out.values[Quantity.TIME_OF_FLIGHT][j]
            t_end = float(tof) if not out.failed[j] else 0.0
            ts = np.arange(0.0, t_end, time_step_s)
            ts = np.append(ts, t_end) if t_end > 0 else np.array([0.0])
            sampler.count += ts.size
            if sampler.count > max_points:
                raise BundleTooLargeError(max_points)
            pts = np.column_stack([ts, vx[j] * ts, vy[j] * ts - 0.5 * GRAVITY * ts * ts, vz[j] * ts])
            result.append(TrajectoryPoints(pts, bool(out.failed[j])))
        return result


class QuadraticDragModel(OdeTrajectoryModel):
    """M2: тяжіння і квадратичний опір повітря зі сталою густиною, сталий вітер (SRS-FUN-02).

    dv/dt = −k·|v − w|·(v − w) − g·ŷ,  k = ρ·C_d·A / (2m),  A = π·d²/4.
    """

    code = "m2_drag"
    version = "1.0.0"
    description = "M2. Квадратичний опір, стала густина повітря, сталий вітер"
    inputs = (_V0, _ELEV, _AZ, _MASS, _CD, _DIAM, _WX, _WZ,
              InputDescriptor("air_density", "kg/m3", "Густина повітря", 1.225))

    def initial_conditions(self, x: FloatArray) -> tuple[FloatArray, Params]:
        s0 = initial_state(x[:, 0], x[:, 1], x[:, 2])
        area = 0.25 * math.pi * x[:, 5] ** 2
        k = 0.5 * x[:, 8] * x[:, 4] * area / x[:, 3]
        return s0, {"k": k, "wx": x[:, 6].copy(), "wz": x[:, 7].copy()}

    def rhs(self, s: FloatArray, p: Params) -> FloatArray:
        vx = s[3] - p["wx"]
        vy = s[4]
        vz = s[5] - p["wz"]
        ks = p["k"] * np.sqrt(vx * vx + vy * vy + vz * vz)
        out = np.empty_like(s)
        out[0:3] = s[3:6]
        out[3] = -ks * vx
        out[4] = -ks * vy - GRAVITY
        out[5] = -ks * vz
        return out


# Нормована залежність C_d(M) / C_d(0) узагальненого навчального тіла (SRS-FUN-04)
MACH_NODES = np.array([0.0, 0.5, 0.7, 0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0])
CD_FACTORS = np.array([1.0, 1.0, 1.02, 1.07, 1.25, 1.55, 1.95, 2.15, 2.20, 2.15, 1.85, 1.55, 1.38, 1.27, 1.13])
# Профіль вітру: множник до вітру на висоті 10 м, степеневий закон з показником 1/7 (SRS-FUN-05)
WIND_HEIGHTS = np.array([0.0, 10.0, 50.0, 100.0, 300.0, 1000.0, 3000.0, 10000.0])
WIND_FACTORS = np.array([0.0, 1.0, 1.258, 1.389, 1.626, 1.931, 2.258, 2.683])


class IsaWindModel(OdeTrajectoryModel):
    """M3: M2 + густина ISA, C_d(M) за таблицею з лінійною інтерполяцією, вітер за висотою
    (таблиця вузлів WIND_HEIGHTS / WIND_FACTORS, масштабована вітром на висоті 10 м)."""

    code = "m3_isa_wind"
    version = "1.0.0"
    description = "M3. Атмосфера ISA, C_d(M), профіль вітру за висотою"
    inputs = (_V0, _ELEV, _AZ, _MASS, _CD, _DIAM,
              InputDescriptor("wind_x", "m/s", "Вітер уздовж x на висоті 10 м", 0.0),
              InputDescriptor("wind_z", "m/s", "Вітер уздовж z на висоті 10 м", 0.0),
              InputDescriptor("launch_altitude", "m", "Висота точки старту над рівнем моря", 0.0))

    def initial_conditions(self, x: FloatArray) -> tuple[FloatArray, Params]:
        s0 = initial_state(x[:, 0], x[:, 1], x[:, 2])
        area = 0.25 * math.pi * x[:, 5] ** 2
        c = 0.5 * x[:, 4] * area / x[:, 3]
        return s0, {"c": c, "wx": x[:, 6].copy(), "wz": x[:, 7].copy(), "h0": x[:, 8].copy()}

    def rhs(self, s: FloatArray, p: Params) -> FloatArray:
        y = s[1]
        rho, a = atmosphere.density_and_sound_speed(y + p["h0"])
        f = np.interp(y, WIND_HEIGHTS, WIND_FACTORS)
        vx = s[3] - p["wx"] * f
        vy = s[4]
        vz = s[5] - p["wz"] * f
        speed = np.sqrt(vx * vx + vy * vy + vz * vz)
        cd_factor = np.interp(speed / a, MACH_NODES, CD_FACTORS)
        ks = p["c"] * rho * cd_factor * speed
        out = np.empty_like(s)
        out[0:3] = s[3:6]
        out[3] = -ks * vx
        out[4] = -ks * vy - GRAVITY
        out[5] = -ks * vz
        return out


BUILTIN_MODELS: tuple[TrajectoryModel, ...] = (VacuumModel(), QuadraticDragModel(), IsaWindModel())
