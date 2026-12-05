"""Адаптери ExecutorPort: ProcessPoolExecutorAdapter (ADR-001) і SequentialExecutor (тести, P = 1).

ProcessPoolExecutorAdapter створює пул зі start method ``spawn`` один раз на сеанс і повторно
використовує його між запусками; при аварії, тайм-ауті чи скасуванні процеси пулу
завершуються (terminate, через 2 с — kill), а новий пул створюється для наступного запуску
(SRS-FUN-29, SRS-NFR-PERF-04, SRS-NFR-RES-02).
"""

from __future__ import annotations

import itertools
import multiprocessing as mp
import os
import time
from collections.abc import Collection
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool

from mcunc.adapters import worker
from mcunc.application.mapping import outcome_from_proto, task_to_proto
from mcunc.domain.chunks import ChunkTask
from mcunc.domain.coordinator import ExecutorFailure, Ticket
from mcunc.domain.registry import PluginRegistry
from mcunc.domain.types import ChunkOutcome, FailureReason
from mcunc.v1 import chunk_executor_pb2 as cpb

KILL_GRACE_S = 2.0


def _decode(data: bytes) -> ChunkOutcome:
    return outcome_from_proto(cpb.ExecuteChunkResponse.FromString(data))


class ProcessPoolExecutorAdapter:
    def __init__(self, workers: int, plugin_dir: str | None = None) -> None:
        self._workers = max(1, workers)
        self._plugin_dir = plugin_dir
        self._pool: ProcessPoolExecutor | None = None
        self._ctx = mp.get_context("spawn")

    @property
    def workers(self) -> int:
        return self._workers

    def configure(self, workers: int) -> None:
        workers = max(1, workers)
        if workers != self._workers:
            self.close()
            self._workers = workers

    def _ensure_pool(self) -> ProcessPoolExecutor:
        if self._pool is None:
            self._pool = ProcessPoolExecutor(
                max_workers=self._workers, mp_context=self._ctx,
                initializer=worker.init_worker, initargs=(self._plugin_dir, os.getpid()),
            )
        return self._pool

    def warm_up(self) -> None:
        """Запускає процеси пулу заздалегідь (імпорт NumPy/SciPy не входить у час першого запуску)."""
        pool = self._ensure_pool()
        list(pool.map(_noop, range(self._workers)))

    def submit(self, task: ChunkTask) -> Ticket:
        payload = task_to_proto(task).SerializeToString()
        return self._ensure_pool().submit(worker.execute_chunk_bytes, payload)

    def wait_any(
        self, tickets: Collection[Ticket], timeout: float
    ) -> list[tuple[Ticket, ChunkOutcome | ExecutorFailure]]:
        futures: list[Future[bytes]] = [t for t in tickets if isinstance(t, Future)]
        done, _ = wait(futures, timeout=timeout, return_when=FIRST_COMPLETED)
        out: list[tuple[Ticket, ChunkOutcome | ExecutorFailure]] = []
        for fut in done:
            try:
                out.append((fut, _decode(fut.result())))
            except BrokenProcessPool as exc:
                out.append((fut, ExecutorFailure(FailureReason.WORKER_CRASHED, f"worker process terminated: {exc}")))
            except Exception as exc:  # виняток у робочому процесі -> аварія чанка (EC-02)
                out.append((fut, ExecutorFailure(FailureReason.WORKER_CRASHED, f"{type(exc).__name__}: {exc}")))
        return out

    def worker_pids(self) -> list[int]:
        pool = self._pool
        procs = getattr(pool, "_processes", None) if pool is not None else None
        return [p.pid for p in (procs or {}).values() if p.pid is not None]

    def abort(self) -> None:
        """Примусово завершує процеси пулу (скасування, аварія, тайм-аут)."""
        pool = self._pool
        if pool is None:
            return
        self._pool = None
        procs = list((getattr(pool, "_processes", None) or {}).values())
        for p in procs:
            if p.is_alive():
                p.terminate()
        deadline = time.monotonic() + KILL_GRACE_S
        for p in procs:
            p.join(max(0.0, deadline - time.monotonic()))
            if p.is_alive():
                p.kill()
                p.join(1.0)
        pool.shutdown(wait=False, cancel_futures=True)

    def close(self) -> None:
        pool = self._pool
        self._pool = None
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)


def _noop(_: int) -> None:
    return None


class SequentialExecutor:
    """Виконання чанків в одному процесі тим самим шляхом байтів protobuf (тести, SRS-NFR-REPR-01)."""

    def __init__(self, registry: PluginRegistry | None = None) -> None:
        self._registry = registry
        self._counter = itertools.count()
        self._ready: dict[int, ChunkOutcome | ExecutorFailure] = {}

    @property
    def workers(self) -> int:
        return 1

    def configure(self, workers: int) -> None:
        return None

    def warm_up(self) -> None:
        return None

    def submit(self, task: ChunkTask) -> Ticket:
        ticket = next(self._counter)
        try:
            payload = task_to_proto(task).SerializeToString()
            self._ready[ticket] = _decode(worker.execute_chunk_bytes(payload, self._registry))
        except Exception as exc:
            self._ready[ticket] = ExecutorFailure(FailureReason.WORKER_CRASHED, f"{type(exc).__name__}: {exc}")
        return ticket

    def wait_any(
        self, tickets: Collection[Ticket], timeout: float
    ) -> list[tuple[Ticket, ChunkOutcome | ExecutorFailure]]:
        return [(t, self._ready.pop(t)) for t in list(tickets) if t in self._ready]

    def worker_pids(self) -> list[int]:
        return []

    def abort(self) -> None:
        self._ready.clear()

    def close(self) -> None:
        self._ready.clear()
