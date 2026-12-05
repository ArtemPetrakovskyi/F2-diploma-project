"""RunExperimentUseCase і ReproduceExperimentUseCase (UC-02, UC-03, UC-05; API-RPC-06, -08, -10).

``CreateRun`` записує запуск зі статусом QUEUED і повертає відповідь до початку обчислень;
алгоритм A1 виконується в окремому потоці запуску, тож потік команд лишається вільним для
``CancelRun``, ``GetRun`` і ``WatchRun``. У сеансі дозволено один активний запуск.
"""

from __future__ import annotations

import math
import threading
import time
import uuid as uuidlib
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from mcunc.application.analysis import analyze
from mcunc.application.context import AccessMode, EngineContext
from mcunc.application.ports import ExperimentRecord, RunCounters, RunRecord
from mcunc.application.progress import RunEvent
from mcunc.domain.chunks import ChunkTask, chunk_inputs
from mcunc.domain.coordinator import CoordinatorPlan, CoordinatorResult, MonteCarloCoordinator
from mcunc.domain.distributions import cholesky_for
from mcunc.domain.errors import McuncError, StatusCode, failed_precondition, invalid_argument, not_found
from mcunc.domain.gum import DerivativeFailedError
from mcunc.domain.seeds import AuxStream, aux_generator, new_root_seed
from mcunc.domain.sensitivity import make_sobol_design, oat_design, sobol_budget
from mcunc.domain.types import FailureReason, FloatArray, Quantity, RunConfig, RunKind, RunProgress, RunStatus

DESIGN_REQUEST_LIMIT = 64 * 1024 * 1024
IN_FLIGHT_LIMIT = 3_355_443


def parse_run_name(name: str) -> tuple[str, str]:
    parts = name.split("/")
    if len(parts) != 4 or parts[0] != "experiments" or parts[2] != "runs":
        raise invalid_argument("name", "expected experiments/{experiment}/runs/{run}")
    return parts[1], parts[3]


def now_iso() -> str:
    from datetime import UTC, datetime

    t = datetime.now(UTC)
    return f"{t:%Y-%m-%dT%H:%M:%S}.{t.microsecond // 1000:03d}Z"


@dataclass
class _ActiveRun:
    record: RunRecord
    thread: threading.Thread
    cancel: threading.Event
    progress: RunProgress


class RunExperimentUseCase:
    def __init__(self, ctx: EngineContext) -> None:
        self._ctx = ctx
        self._lock = threading.Lock()
        self._active: dict[str, _ActiveRun] = {}

    # ------------------------------------------------------------------ перевірки CreateRun

    def check_run(self, exp: ExperimentRecord, cfg: RunConfig) -> None:
        """Серверні умови CreateRun, що залежать від експерименту (AF-02D)."""
        s = self._ctx.settings
        if cfg.workers > s.max_workers:
            raise invalid_argument("run.workers", f"workers must not exceed max_workers = {s.max_workers}",
                                   reason="WORKERS_EXCEED_LIMIT")
        if cfg.workers * cfg.chunk_size > IN_FLIGHT_LIMIT:
            raise invalid_argument("run.workers", "workers × chunk_size must not exceed 3355443",
                                   reason="IN_FLIGHT_MEMORY_EXCEEDED")
        self._check_design(exp, cfg)
        if cfg.analysis.store_samples:
            need = int(1.2 * 5 * cfg.n_max * 8)
            free = self._ctx.disk_free(self._ctx.repository.database_path)
            if free < need:
                raise failed_precondition("STORAGE_INSUFFICIENT", "not enough free disk space for samples",
                                          required=str(need), available=str(free))

    def _check_design(self, exp: ExperimentRecord, cfg: RunConfig) -> None:
        """Умови запусків SOBOL та OAT (план чутливості)."""
        d_r = len(exp.config.random_inputs)
        model = self._ctx.registry.model(exp.config.model_code).model
        if cfg.kind != RunKind.MONTE_CARLO:
            if cfg.adaptive is not None:
                raise invalid_argument("run.adaptive", "adaptive N is supported only for RUN_KIND_MONTE_CARLO",
                                       reason="ADAPTIVE_REQUIRES_MONTE_CARLO")
            if d_r == 0:
                raise invalid_argument("run.kind", "sensitivity analysis requires at least one random input",
                                       reason="NO_RANDOM_INPUTS")
            if cfg.chunk_size * len(model.inputs) * 8 > DESIGN_REQUEST_LIMIT:
                raise invalid_argument("run.chunk_size", "chunk_size × d × 8 B must not exceed 64 MiB",
                                       reason="CHUNK_TOO_LARGE")
        if cfg.kind == RunKind.SOBOL:
            if exp.config.correlations:
                raise invalid_argument("run.kind", "Sobol indices require independent inputs (no correlations)",
                                       reason="SOBOL_REQUIRES_INDEPENDENT_INPUTS")
            if sobol_budget(cfg.sobol_log2_n, d_r) > cfg.n_max:
                raise invalid_argument("run.sobol_log2_n", "2^sobol_log2_n × (d_r + 2) must not exceed n_max",
                                       reason="SOBOL_BUDGET_EXCEEDS_N_MAX")
        if cfg.kind == RunKind.OAT and 1 + 2 * d_r > cfg.n_max:
            raise invalid_argument("run.n_max", "OAT requires n_max ≥ 1 + 2·d_r", reason="OAT_BUDGET_EXCEEDS_N_MAX")

    # ------------------------------------------------------------------ CreateRun / CancelRun

    def create_run(self, exp: ExperimentRecord, cfg: RunConfig, reproduces: str | None = None) -> RunRecord:
        if exp.deleted_at is not None:
            raise failed_precondition("EXPERIMENT_DELETED", "experiment has been deleted")
        self.check_run(exp, cfg)
        if cfg.root_seed < 0:
            cfg = replace(cfg, root_seed=new_root_seed())
        record = self._ctx.repository.create_run(str(uuidlib.uuid4()), exp.uuid, cfg, self._ctx.environment,
                                                 reproduces)
        cancel = threading.Event()
        progress = RunProgress(0, 0, math.ceil(cfg.n_max / cfg.chunk_size), 0, 0)
        self._ctx.publisher.publish(RunEvent(record.name, RunStatus.QUEUED, progress, now_iso()))
        thread = threading.Thread(target=self._execute, args=(record, exp, cancel), name=f"run-{record.uuid[:8]}",
                                  daemon=True)
        with self._lock:
            self._active[record.uuid] = _ActiveRun(record, thread, cancel, progress)
        thread.start()
        return record

    def cancel(self, run_uuid: str) -> None:
        with self._lock:
            active = self._active.get(run_uuid)
        if active is None:
            rec = self._ctx.repository.get_run(run_uuid)
            if rec is None:
                raise not_found(run_uuid)
            if rec.status.terminal:
                raise failed_precondition("RUN_TERMINAL", f"run is already {rec.status.name}")
            raise failed_precondition("RUN_TERMINAL", "run is not active in this session")
        active.cancel.set()

    def wait(self, run_uuid: str, timeout: float | None = None) -> None:
        with self._lock:
            active = self._active.get(run_uuid)
        if active is not None:
            active.thread.join(timeout)

    def live_progress(self, run_uuid: str) -> RunProgress | None:
        with self._lock:
            active = self._active.get(run_uuid)
        return None if active is None else active.progress

    def cancel_all(self) -> None:
        with self._lock:
            actives = list(self._active.values())
        for a in actives:
            a.cancel.set()
        for a in actives:
            a.thread.join(10.0)

    # ------------------------------------------------------------------ виконання (потік запуску)

    def _plan(self, record: RunRecord, exp: ExperimentRecord, on_progress: object) -> tuple[CoordinatorPlan, int]:
        cfg, ec = record.config, exp.config
        entry = self._ctx.registry.model(ec.model_code)
        base: dict[str, Any] = {
            "run_id": record.uuid, "root_seed": cfg.root_seed, "model_code": ec.model_code,
            "model_version": ec.model_version, "plugin_sha256": entry.plugin_sha256 or "",
            "settings": ec.settings, "quantities": tuple(Quantity), "timeout_s": self._ctx.settings.chunk_timeout_s,
        }
        if cfg.kind == RunKind.MONTE_CARLO:
            chol = cholesky_for(ec.inputs, ec.correlations)
            inputs = ec.ordered_inputs

            def factory(k: int, m: int) -> ChunkTask:
                return ChunkTask(chunk_index=k, chunk_length=m, inputs=inputs, cholesky_lower=chol, **base)
            n_total = cfg.n_max
        else:
            if cfg.kind == RunKind.SOBOL:
                design = make_sobol_design(entry.model, ec.inputs, 2**cfg.sobol_log2_n,
                                           aux_generator(cfg.root_seed, AuxStream.SOBOL_DESIGN),
                                           self._ctx.registry.distributions)
                rows_fn: Callable[[int, int], FloatArray] = design.rows
                n_total = design.total_rows
            else:
                matrix = oat_design(entry.model, ec.inputs, self._ctx.registry.distributions)
                n_total = matrix.shape[0]

                def oat_rows(a: int, b: int) -> FloatArray:
                    return matrix[a:b]
                rows_fn = oat_rows

            def factory(k: int, m: int) -> ChunkTask:
                start = k * cfg.chunk_size
                return ChunkTask(chunk_index=k, chunk_length=m, design=rows_fn(start, start + m), **base)
        plan = CoordinatorPlan(
            n_max=n_total, chunk_size=cfg.chunk_size, workers=cfg.workers, task_factory=factory,
            adaptive=cfg.adaptive, pilot_n=self._ctx.settings.pilot_n,
            chunk_timeout_s=self._ctx.settings.chunk_timeout_s,
        )
        return plan, n_total

    def _random_matrix(self, record: RunRecord, exp: ExperimentRecord, plan: CoordinatorPlan,
                       result: CoordinatorResult) -> FloatArray:
        """Відтворює вибірку випадкових вхідних величин (для SRC) з тих самих потоків чанків."""
        entry = self._ctx.registry.model(exp.config.model_code)
        index = entry.model.input_index()
        cols = [index[q.code] for q in exp.config.random_inputs]
        parts = [chunk_inputs(plan.task_factory(c.chunk_index, c.n_values), self._ctx.registry)[:, cols]
                 for c in result.chunks]
        return np.vstack(parts)

    def _execute(self, record: RunRecord, exp: ExperimentRecord, cancel: threading.Event) -> None:
        ctx = self._ctx
        started = time.monotonic()
        name = record.name
        log = {"run_id": record.uuid, "seed": record.config.root_seed, "N": record.config.n_max,
               "model": exp.config.model_code}

        def publish(status: RunStatus, progress: RunProgress) -> None:
            with self._lock:
                if record.uuid in self._active:
                    self._active[record.uuid].progress = progress
            ctx.publisher.publish(RunEvent(name, status, progress, now_iso()))

        last = RunProgress()
        try:
            plan, n_total = self._plan(record, exp, publish)
            ctx.repository.mark_running(record.uuid, RunCounters(min(n_total, record.config.n_max), 0, 0))
            ctx.executor.configure(record.config.workers)

            def on_progress(p: RunProgress) -> None:
                nonlocal last
                last = p
                publish(RunStatus.RUNNING, p)

            result = MonteCarloCoordinator(ctx.executor, on_progress).run(plan, cancel)
            counters = RunCounters(min(result.planned_chunks * record.config.chunk_size, n_total),
                                   result.n_completed, result.n_failed)
            if result.status == RunStatus.CANCELLED:
                ctx.repository.finish_run(record.uuid, RunStatus.CANCELLED, None, counters)
                ctx.logger.info("RUN_CANCELLED", duration=time.monotonic() - started, **log)
                publish(RunStatus.CANCELLED, last)
                return
            if result.status == RunStatus.FAILED:
                ctx.repository.finish_run(record.uuid, RunStatus.FAILED, result.failure_reason, counters)
                ctx.logger.error("RUN_FAILED", reason=result.failure_reason.name if result.failure_reason else "",
                                 detail=result.detail, duration=time.monotonic() - started, **log)
                publish(RunStatus.FAILED, last)
                return
            model = ctx.registry.model(exp.config.model_code).model
            try:
                results = analyze(exp.config, record.config, result, model, ctx.registry,
                                  lambda: self._random_matrix(record, exp, plan, result))
            except DerivativeFailedError as exc:
                ctx.repository.finish_run(record.uuid, RunStatus.FAILED, FailureReason.DERIVATIVE_FAILED, counters)
                ctx.logger.error("RUN_FAILED", reason="DERIVATIVE_FAILED", detail=exc.message,
                                 duration=time.monotonic() - started, **log)
                publish(RunStatus.FAILED, last)
                return
            match = self._reproduction_match(record, results) if record.reproduces_run_uuid else None
            ctx.repository.save_run_results(record.uuid, results, counters, result.target_reached, match)
            ctx.logger.info("RUN_SUCCEEDED", duration=time.monotonic() - started, n_completed=result.n_completed,
                            n_failed=result.n_failed, chunks=result.planned_chunks,
                            target_reached=result.target_reached, reproduces_run_id=record.reproduces_run_uuid,
                            reproduction_match=match, **log)
            publish(RunStatus.SUCCEEDED, RunProgress(result.planned_chunks, result.planned_chunks,
                                                     result.max_chunks, result.n_completed, result.n_failed))
        except Exception as exc:  # EF-02D та непередбачені збої: FAILED / INTERNAL
            ctx.executor.abort()
            ctx.logger.error("RUN_FAILED", reason="INTERNAL", detail=f"{type(exc).__name__}: {exc}",
                             duration=time.monotonic() - started, **log)
            try:
                ctx.repository.finish_run(record.uuid, RunStatus.FAILED, FailureReason.INTERNAL,
                                          RunCounters(last.n_completed, last.n_completed, last.n_failed))
            except Exception as db_exc:  # статус виправить відновлення при старті (EF-02E)
                ctx.logger.error("RUN_STATUS_WRITE_FAILED", detail=str(db_exc), **log)
            publish(RunStatus.FAILED, last)
        finally:
            with self._lock:
                self._active.pop(record.uuid, None)

    def _reproduction_match(self, record: RunRecord, results: object) -> bool:
        assert record.reproduces_run_uuid is not None
        source = {(k, q): sha for k, q, sha in self._ctx.repository.load_digests(record.reproduces_run_uuid)}
        new = {(s.chunk_index, s.quantity): s.sha256 for s in results.samples}  # type: ignore[attr-defined]
        match = source == new
        if not match:
            diff = sorted(k for k in set(source) | set(new) if source.get(k) != new.get(k))
            first = diff[0] if diff else None
            self._ctx.logger.warning("REPRODUCTION_MISMATCH", run_id=record.uuid,
                                     reproduces_run_id=record.reproduces_run_uuid,
                                     chunk_index=first[0] if first else None,
                                     quantity=first[1].name if first else None)
        return match


class ReproduceExperimentUseCase:
    """UC-05: відтворення запуску за збереженим seed (SRS-FUN-49, SRS-NFR-REPR-02)."""

    def __init__(self, ctx: EngineContext, runs: RunExperimentUseCase) -> None:
        self._ctx = ctx
        self._runs = runs

    def reproduce(self, name: str) -> RunRecord:
        if self._ctx.access_mode != AccessMode.USER:
            raise McuncError(StatusCode.PERMISSION_DENIED, "ACCESS_MODE_INSUFFICIENT",
                             "ReproduceRun requires ACCESS_MODE_USER")
        exp_uuid, run_uuid = parse_run_name(name)
        source = self._ctx.repository.get_run(run_uuid)
        if source is None or source.experiment_uuid != exp_uuid:
            raise not_found(name)
        if source.status != RunStatus.SUCCEEDED:
            raise failed_precondition("SOURCE_RUN_NOT_SUCCEEDED", f"source run is {source.status.name}")
        exp = self._ctx.repository.get_experiment(exp_uuid)
        if exp is None:
            raise not_found(f"experiments/{exp_uuid}")
        self._check_model(exp)
        self._check_digests(source)
        cfg = replace(source.config, workers=min(source.config.workers, self._ctx.settings.max_workers))
        return self._runs.create_run(exp, cfg, reproduces=run_uuid)

    def _check_model(self, exp: ExperimentRecord) -> None:
        """Версія моделі й SHA-256 плагіна мають збігатися з тими, що були під час вихідного запуску."""
        entry = self._ctx.registry.model(exp.config.model_code)
        if entry.model.version != exp.config.model_version or (entry.plugin_sha256 or None) != exp.plugin_sha256:
            raise failed_precondition("MODEL_VERSION_MISMATCH", "registered model differs from the source run model",
                                      expected=exp.plugin_sha256 or exp.config.model_version,
                                      actual=entry.plugin_sha256 or entry.model.version)

    def _check_digests(self, source: RunRecord) -> None:
        """Дайджести всіх ⌈N/K⌉ чанків вихідного запуску мають бути збережені (порівняння бітового збігу)."""
        digests = self._ctx.repository.load_digests(source.uuid)
        expected_chunks = math.ceil(source.n_planned / source.config.chunk_size)
        chunks = {k for k, _, _ in digests}
        if chunks != set(range(expected_chunks)) or len(digests) != expected_chunks * len(Quantity):
            raise failed_precondition("SOURCE_DIGESTS_INCOMPLETE",
                                      f"expected {expected_chunks * len(Quantity)} digests, found {len(digests)}")
