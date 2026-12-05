"""Контекст сеансу Compute Engine: залежності, впроваджені CompositionRoot через конструктор."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Protocol

from mcunc.application.ports import LoggerPort, ReportRendererPort, RepositoryPort
from mcunc.application.progress import ProgressPublisher
from mcunc.domain.coordinator import ExecutorPort
from mcunc.domain.registry import PluginRegistry
from mcunc.domain.types import Environment


class AccessMode(IntEnum):
    """Значення збігаються з enum ``mcunc.v1.AccessMode``."""

    GUEST = 1
    USER = 2


class ManagedExecutor(ExecutorPort, Protocol):
    def configure(self, workers: int) -> None: ...

    def worker_pids(self) -> list[int]: ...

    def close(self) -> None: ...


@dataclass
class EngineSettings:
    chunk_timeout_s: float = 300.0
    pilot_n: int = 20_000
    max_workers: int = 1


@dataclass
class EngineContext:
    access_mode: AccessMode
    profile_name: str
    owner_id: int | None
    repository: RepositoryPort
    registry: PluginRegistry
    executor: ManagedExecutor
    renderer: ReportRendererPort
    logger: LoggerPort
    publisher: ProgressPublisher
    environment: Environment
    settings: EngineSettings
    disk_free: Callable[[str], int]
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def database_uri(self) -> str:
        return f"file:{self.repository.database_path}?mode=ro"
