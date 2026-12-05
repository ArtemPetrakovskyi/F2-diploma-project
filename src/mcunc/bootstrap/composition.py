"""CompositionRoot: єдине місце створення конкретних адаптерів і впровадження залежностей
через конструктори (2.1.2, Ports & Adapters + DI).

Режим Гість відкриває лише тимчасову БД сеансу в ``tempfile.mkdtemp()`` (права 0700), що
видаляється при завершенні ядра; залишки попередніх сеансів старші за 24 год видаляються під
час наступного старту (SRS-FUN-51; 2.4.2, п. 5).
"""

from __future__ import annotations

import os
import platform
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import scipy

import mcunc
from mcunc.adapters.executor import ProcessPoolExecutorAdapter, SequentialExecutor
from mcunc.adapters.logger import StructuredLogger
from mcunc.adapters.reports import ReportRenderers
from mcunc.adapters.sqlite_repository import SqliteExperimentRepository
from mcunc.application.context import AccessMode, EngineContext, EngineSettings
from mcunc.application.handlers import Services, build_handlers, build_services
from mcunc.application.progress import ProgressPublisher
from mcunc.bootstrap.plugins import PluginLoadReport, load_plugins
from mcunc.domain.registry import PluginRegistry
from mcunc.domain.types import Environment
from mcunc.middleware.pipeline import (
    AccessPolicyGuard,
    CommandBus,
    GlobalErrorHandler,
    RequestPipeline,
    RequestValidator,
)

GUEST_PREFIX = "mcunc-guest-"
GUEST_MAX_AGE_S = 24 * 3600


def data_home() -> Path:
    env = os.environ.get("MCUNC_HOME")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "mcunc"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "mcunc"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "mcunc"


def physical_cores() -> int:
    try:
        import psutil

        return int(psutil.cpu_count(logical=False) or os.cpu_count() or 1)
    except ImportError:  # pragma: no cover
        return os.cpu_count() or 1


def current_environment() -> Environment:
    return Environment(
        engine_version=mcunc.__version__,
        python_version=platform.python_version(),
        numpy_version=np.__version__,
        scipy_version=scipy.__version__,
        platform=platform.platform()[:128] or sys.platform,
    )


def cleanup_stale_guest_dirs(now: float | None = None) -> int:
    now = now or time.time()
    removed = 0
    for entry in Path(tempfile.gettempdir()).glob(GUEST_PREFIX + "*"):
        try:
            if entry.is_dir() and now - entry.stat().st_mtime > GUEST_MAX_AGE_S:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed


@dataclass
class EngineConfig:
    access_mode: AccessMode = AccessMode.GUEST
    profile: str = "default"
    db_path: str | None = None
    plugins_dir: str | None = None
    max_workers: int | None = None
    log_path: str | None = None
    executor: str = "process"  # process | sequential
    chunk_timeout_s: float = 300.0


@dataclass
class Engine:
    ctx: EngineContext
    services: Services
    pipeline: RequestPipeline
    errors: GlobalErrorHandler
    plugin_report: PluginLoadReport
    guest_dir: str | None = None
    orphan_runs: list[str] = field(default_factory=list)

    def close(self) -> None:
        self.services.runs.cancel_all()
        self.ctx.executor.close()
        repo = self.ctx.repository
        if isinstance(repo, SqliteExperimentRepository):
            repo.close()
        logger = self.ctx.logger
        if isinstance(logger, StructuredLogger):
            logger.close()
        if self.guest_dir:
            shutil.rmtree(self.guest_dir, ignore_errors=True)


def _database_path(config: EngineConfig) -> tuple[str, str | None]:
    """БД сеансу гостя (тимчасовий каталог) або профілю користувача; повертає (шлях, каталог гостя)."""
    if config.access_mode == AccessMode.GUEST:
        cleanup_stale_guest_dirs()
        guest_dir = tempfile.mkdtemp(prefix=GUEST_PREFIX)
        return os.path.join(guest_dir, "session.db"), guest_dir
    if config.db_path:
        return config.db_path, None
    profile_dir = data_home() / "profiles" / config.profile
    profile_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    return str(profile_dir / "mcunc.db"), None


def _log_path(config: EngineConfig, guest_dir: str | None) -> str | None:
    if config.log_path is not None:
        return config.log_path
    try:
        log_dir = data_home() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        return str(log_dir / "mcunc.jsonl")
    except OSError:
        return os.path.join(guest_dir, "mcunc.jsonl") if guest_dir else None


def build_engine(config: EngineConfig) -> Engine:
    db_path, guest_dir = _database_path(config)
    logger = StructuredLogger(_log_path(config, guest_dir))

    registry = PluginRegistry.with_builtins()
    report = load_plugins(Path(config.plugins_dir) if config.plugins_dir else None, registry)
    for rejected in report.rejected:
        logger.security("PLUGIN_REJECTED", plugin=rejected.plugin, reason=rejected.reason, detail=rejected.detail)

    repository = SqliteExperimentRepository(db_path)
    repository.register_models([(e.model.code, e.model.version, e.plugin_sha256) for e in registry.models()])
    orphans = repository.recover_orphan_runs()
    for run_id in orphans:
        logger.warning("ORPHAN_RUN_RECOVERED", run_id=run_id)
    owner_id = repository.ensure_profile(config.profile) if config.access_mode == AccessMode.USER else None

    max_workers = config.max_workers or physical_cores()
    executor: ProcessPoolExecutorAdapter | SequentialExecutor = (
        SequentialExecutor(registry) if config.executor == "sequential"
        else ProcessPoolExecutorAdapter(min(max_workers, physical_cores()), config.plugins_dir))

    ctx = EngineContext(
        access_mode=config.access_mode,
        profile_name=config.profile,
        owner_id=owner_id,
        repository=repository,
        registry=registry,
        executor=executor,
        renderer=ReportRenderers(),
        logger=logger,
        publisher=ProgressPublisher(),
        environment=current_environment(),
        settings=EngineSettings(chunk_timeout_s=config.chunk_timeout_s, max_workers=max_workers),
        disk_free=lambda p: shutil.disk_usage(os.path.dirname(os.path.abspath(p))).free,
    )
    services = build_services(ctx)
    bus = CommandBus()
    for method, handler in build_handlers(ctx, services).items():
        bus.register(method, handler)
    guard = AccessPolicyGuard(config.access_mode, logger)
    pipeline = RequestPipeline(RequestValidator(max_workers, logger, registry.distributions), guard, bus)
    logger.info("ENGINE_STARTED", mode=config.access_mode.name, database=db_path, max_workers=max_workers,
                plugins=[name for name, _ in report.loaded])
    return Engine(ctx, services, pipeline, GlobalErrorHandler(logger), report, guest_dir, orphans)
