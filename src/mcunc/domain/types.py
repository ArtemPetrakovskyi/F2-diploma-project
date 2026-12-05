"""Доменні типи: вихідні величини, конфігурація експерименту і запуску.

Відповідають повідомленням контракту ``mcunc.v1`` (docs/api) і таблицям схеми БД
(docs/data/schema.sql); перетворення DTO -> домен виконує прикладний шар поле за полем
(захист від Mass Assignment, 2.4.2, п. 7).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]


class Quantity(IntEnum):
    """Вихідна величина траєкторії; номери збігаються з enum ``mcunc.v1.Quantity``."""

    RANGE = 1
    TIME_OF_FLIGHT = 2
    MAX_HEIGHT = 3
    IMPACT_X = 4
    IMPACT_Z = 5


ALL_QUANTITIES: tuple[Quantity, ...] = tuple(Quantity)


class RunKind(IntEnum):
    MONTE_CARLO = 1
    SOBOL = 2
    OAT = 3


class RunStatus(IntEnum):
    QUEUED = 1
    RUNNING = 2
    SUCCEEDED = 3
    FAILED = 4
    CANCELLED = 5

    @property
    def terminal(self) -> bool:
        return self in (RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED)


class FailureReason(IntEnum):
    FAILURE_RATE_EXCEEDED = 1
    WORKER_CRASHED = 2
    CHUNK_TIMEOUT = 3
    DERIVATIVE_FAILED = 4
    INTERNAL = 5


@dataclass(frozen=True)
class DistributionSpec:
    """Розподіл вхідної величини: тип (ім'я в БД) і параметри (імена ``distribution_parameter``)."""

    kind: str
    params: tuple[tuple[str, float], ...] = ()
    empirical: tuple[float, ...] | None = None

    def param(self, name: str) -> float:
        for key, value in self.params:
            if key == name:
                return value
        raise KeyError(name)

    @property
    def param_dict(self) -> dict[str, float]:
        return dict(self.params)


@dataclass(frozen=True)
class InputSpec:
    """Вхідна величина експерименту (таблиця ``input_quantity``)."""

    ordinal: int
    code: str
    unit: str
    fixed_value: float | None = None
    distribution: DistributionSpec | None = None

    @property
    def is_random(self) -> bool:
        return self.distribution is not None


@dataclass(frozen=True)
class CorrelationSpec:
    i: int
    j: int
    rho: float


@dataclass(frozen=True)
class IntegratorSettings:
    """Метод інтегрування: ``RK4`` (step_s) або ``DOPRI5`` (rtol, atol)."""

    method: str
    step_s: float | None = None
    rtol: float | None = None
    atol: float | None = None


@dataclass(frozen=True)
class SimulationSettings:
    integrator: IntegratorSettings
    impact_height_m: float = 0.0
    max_steps: int = 100_000


@dataclass(frozen=True)
class ExperimentConfig:
    """Конфігурація експерименту (таблиці experiment, input_quantity, distribution_parameter,
    correlation_coefficient)."""

    title: str
    model_code: str
    model_version: str
    settings: SimulationSettings
    inputs: tuple[InputSpec, ...]
    correlations: tuple[CorrelationSpec, ...] = ()

    @property
    def random_inputs(self) -> tuple[InputSpec, ...]:
        return tuple(q for q in sorted(self.inputs, key=lambda q: q.ordinal) if q.is_random)

    @property
    def ordered_inputs(self) -> tuple[InputSpec, ...]:
        return tuple(sorted(self.inputs, key=lambda q: q.ordinal))


@dataclass(frozen=True)
class AdaptiveStop:
    quantity: Quantity
    target_std_error: float


@dataclass(frozen=True)
class AnalysisOptions:
    quantile_levels: tuple[float, ...] = (0.025, 0.5, 0.975)
    coverage_probability: float = 0.95
    bootstrap_resamples: int = 0
    validate_against_gum: bool = False
    store_samples: bool = False
    ellipse_probabilities: tuple[float, ...] = ()


@dataclass(frozen=True)
class RunConfig:
    """Параметри запуску (таблиця ``simulation_run``)."""

    kind: RunKind
    root_seed: int
    chunk_size: int
    workers: int
    n_max: int
    analysis: AnalysisOptions
    adaptive: AdaptiveStop | None = None
    sobol_log2_n: int = 0


@dataclass
class RunProgress:
    completed_chunks: int = 0
    planned_chunks: int = 0
    max_chunks: int = 0
    n_completed: int = 0
    n_failed: int = 0

    @property
    def fraction(self) -> float:
        return self.completed_chunks / self.planned_chunks if self.planned_chunks else 0.0


@dataclass(frozen=True)
class Environment:
    engine_version: str
    python_version: str
    numpy_version: str
    scipy_version: str
    platform: str


@dataclass
class ChunkOutcome:
    """Результат одного чанка (ExecuteChunkResponse)."""

    chunk_index: int
    n_values: int
    n_failed: int
    outputs: dict[Quantity, FloatArray] = field(default_factory=dict)
    wall_time_s: float = 0.0
