"""Порти прикладного шару: RepositoryPort, ReportRendererPort, LoggerPort (2.3.1, рівень 3 (в)).

Порти належать прикладному шару; адаптери виходу їх реалізують. ExecutorPort належить
доменному шару (mcunc.domain.coordinator), оскільки ним користується MonteCarloCoordinator.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np

from mcunc.domain.gum import GumQuantityResult
from mcunc.domain.sensitivity import IndexEstimate
from mcunc.domain.statistics import ConvergencePoint, Ellipse, IntervalEstimate, NormalityResult, QuantityStatistics
from mcunc.domain.types import Environment, ExperimentConfig, FailureReason, Quantity, RunConfig, RunStatus


@dataclass
class ExperimentRecord:
    uuid: str
    config: ExperimentConfig
    frozen: bool
    created_at: str
    updated_at: str
    deleted_at: str | None
    row_version: int
    plugin_sha256: str | None = None
    input_codes: dict[int, str] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"experiments/{self.uuid}"


@dataclass
class RunRecord:
    uuid: str
    experiment_uuid: str
    config: RunConfig
    status: RunStatus
    environment: Environment
    created_at: str
    failure_reason: FailureReason | None = None
    n_planned: int = 0
    n_completed: int = 0
    n_failed: int = 0
    target_reached: bool | None = None
    samples_stored: bool = False
    reproduces_run_uuid: str | None = None
    reproduction_match: bool | None = None
    started_at: str | None = None
    finished_at: str | None = None

    @property
    def name(self) -> str:
        return f"experiments/{self.experiment_uuid}/runs/{self.uuid}"


@dataclass(frozen=True)
class SampleChunk:
    quantity: Quantity
    chunk_index: int
    n_values: int
    sha256: str  # SHA-256 масиву values_f64le (little-endian) до стиснення
    values: np.ndarray | None  # зберігається як ZLIB_F64LE лише при store_samples


@dataclass
class RunResults:
    statistics: dict[Quantity, QuantityStatistics] = field(default_factory=dict)
    intervals: list[tuple[Quantity, IntervalEstimate]] = field(default_factory=list)
    normality: list[tuple[Quantity, NormalityResult]] = field(default_factory=list)
    ellipses: list[Ellipse] = field(default_factory=list)
    sensitivity: list[tuple[Quantity, IndexEstimate]] = field(default_factory=list)
    gum: list[GumQuantityResult] = field(default_factory=list)
    convergence: list[tuple[Quantity, ConvergencePoint]] = field(default_factory=list)
    samples: list[SampleChunk] = field(default_factory=list)


@dataclass
class RunCounters:
    n_planned: int
    n_completed: int
    n_failed: int


@dataclass(frozen=True)
class PageKey:
    created_at: str
    row_id: int


class RepositoryPort(Protocol):
    def schema_version(self) -> int: ...

    def register_models(self, models: Sequence[tuple[str, str, str | None]]) -> None: ...

    def ensure_profile(self, display_name: str) -> int: ...

    def create_experiment(self, uuid: str, config: ExperimentConfig, owner_id: int | None) -> ExperimentRecord: ...

    def get_experiment(self, uuid: str) -> ExperimentRecord | None: ...

    def list_experiments(
        self, page_size: int, after: PageKey | None, show_deleted: bool
    ) -> tuple[list[ExperimentRecord], PageKey | None]: ...

    def soft_delete_experiment(self, uuid: str, row_version: int) -> ExperimentRecord: ...

    def create_run(
        self, run_uuid: str, experiment_uuid: str, config: RunConfig, environment: Environment,
        reproduces_run_uuid: str | None = None,
    ) -> RunRecord: ...

    def get_run(self, uuid: str) -> RunRecord | None: ...

    def active_run(self) -> RunRecord | None: ...

    def mark_running(self, uuid: str, counters: RunCounters) -> None: ...

    def finish_run(
        self, uuid: str, status: RunStatus, reason: FailureReason | None, counters: RunCounters
    ) -> None: ...

    def save_run_results(
        self, uuid: str, results: RunResults, counters: RunCounters, target_reached: bool | None,
        reproduction_match: bool | None,
    ) -> None: ...

    def load_results(self, uuid: str) -> RunResults: ...

    def load_digests(self, uuid: str) -> list[tuple[int, Quantity, str]]: ...

    def load_samples(self, uuid: str, quantity: Quantity) -> np.ndarray | None: ...

    def replace_gum_results(self, uuid: str, gum: Sequence[GumQuantityResult],
                            coefficients: Sequence[tuple[Quantity, IndexEstimate]]) -> None: ...

    def record_export(self, run_uuid: str, fmt: str, file_name: str, sha256: str, size_bytes: int) -> None: ...

    def recover_orphan_runs(self) -> list[str]: ...

    def model_plugin_sha(self, code: str, version: str) -> str | None: ...

    @property
    def database_path(self) -> str: ...


@dataclass
class ReportContext:
    """Дані звіту, незалежні від формату."""

    experiment: ExperimentRecord
    run: RunRecord
    results: RunResults
    histograms: dict[Quantity, tuple[list[float], list[int]]]
    generated_at: str


class ReportRendererPort(Protocol):
    def render(self, fmt: str, context: ReportContext) -> bytes: ...

    def write_atomic(self, path: str, data: bytes, overwrite: bool) -> tuple[str, int]:
        """Атомарний запис (тимчасовий файл 0600 → fsync → os.replace); повертає (sha256, розмір)."""
        ...


class LoggerPort(Protocol):
    def info(self, event: str, **fields: Any) -> None: ...

    def warning(self, event: str, **fields: Any) -> None: ...

    def error(self, event: str, **fields: Any) -> None: ...

    def security(self, event: str, **fields: Any) -> None: ...
