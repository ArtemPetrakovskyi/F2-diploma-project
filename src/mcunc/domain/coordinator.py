"""MonteCarloCoordinator: паралельний метод Монте-Карло з адаптивним вибором N (алгоритм A1, A1.1).

Вимоги: SRS-FUN-19…29, SRS-NFR-REPR-01, SRS-NFR-PERF-04; рішення ADR-001. Координатор не
знає механізму паралельного виконання: він працює через ``ExecutorPort``. Результати
агрегуються за індексом чанка, а рішення A1.1 приймається лише після завершення всіх
запланованих чанків, тому результат не залежить від P і порядку завершення процесів.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Collection, Hashable
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from mcunc.domain.chunks import ChunkTask
from mcunc.domain.types import (
    AdaptiveStop,
    ChunkOutcome,
    FailureReason,
    FloatArray,
    Quantity,
    RunProgress,
    RunStatus,
)

PILOT_N = 20_000
FAILURE_THRESHOLD = 0.01
EARLY_CHECK_N = 10_000
WAIT_S = 0.5


@dataclass(frozen=True)
class ExecutorFailure:
    """Збій виконання чанка, виявлений адаптером (EC-02, EC-03)."""

    reason: FailureReason
    detail: str


Ticket = Hashable


class ExecutorPort(Protocol):
    """Порт виконання чанків (ADR-001); реалізації — ProcessPoolExecutorAdapter, SequentialExecutor."""

    def submit(self, task: ChunkTask) -> Ticket: ...

    def wait_any(
        self, tickets: Collection[Ticket], timeout: float
    ) -> list[tuple[Ticket, ChunkOutcome | ExecutorFailure]]: ...

    def abort(self) -> None: ...


class CancelToken(Protocol):
    def is_set(self) -> bool: ...


@dataclass(frozen=True)
class CoordinatorPlan:
    n_max: int
    chunk_size: int
    workers: int
    task_factory: Callable[[int, int], ChunkTask]
    adaptive: AdaptiveStop | None = None
    pilot_n: int = PILOT_N
    failure_threshold: float = FAILURE_THRESHOLD
    early_check_n: int = EARLY_CHECK_N
    chunk_timeout_s: float = 300.0


@dataclass
class CoordinatorResult:
    status: RunStatus
    failure_reason: FailureReason | None = None
    chunks: list[ChunkOutcome] = field(default_factory=list)
    n_ok: int = 0
    n_failed: int = 0
    planned_chunks: int = 0
    max_chunks: int = 0
    target_reached: bool | None = None
    detail: str = ""

    @property
    def n_completed(self) -> int:
        return self.n_ok + self.n_failed

    def values(self, q: Quantity) -> FloatArray:
        """Конкатенація вибірки величини q у порядку індексів чанків (NaN — невдалі траєкторії)."""
        if not self.chunks:
            return np.empty(0)
        return np.concatenate([c.outputs[q] for c in self.chunks])


def plan_next(
    chunks: dict[int, ChunkOutcome], c_plan: int, c_max: int, chunk_size: int, adaptive: AdaptiveStop | None
) -> tuple[bool, bool | None, int]:
    """A1.1. Повертає (changed, target_reached, новий C_plan)."""
    if adaptive is None:
        return False, None, c_plan
    y = np.concatenate([chunks[k].outputs[adaptive.quantity] for k in range(c_plan)])
    y = y[np.isfinite(y)]
    n = int(y.size)
    if n < 2:
        return False, False, c_plan
    sigma = float(np.std(y, ddof=1))
    se = sigma / math.sqrt(n)
    if se <= adaptive.target_std_error:
        return False, True, c_plan
    if c_plan >= c_max:
        return False, False, c_plan
    n_req = math.ceil((sigma / adaptive.target_std_error) ** 2)
    c_new = math.ceil(1.1 * n_req / chunk_size)
    return True, None, min(c_max, max(c_plan + 1, c_new))


class MonteCarloCoordinator:
    def __init__(
        self,
        executor: ExecutorPort,
        on_progress: Callable[[RunProgress], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wait_s: float = WAIT_S,
    ) -> None:
        self._executor = executor
        self._on_progress = on_progress
        self._clock = clock
        self._wait_s = wait_s

    def _publish(self, progress: RunProgress) -> None:
        if self._on_progress is not None:
            self._on_progress(progress)

    def run(self, plan: CoordinatorPlan, cancel: CancelToken) -> CoordinatorResult:  # noqa: C901 - кроки A1
        k_size = plan.chunk_size
        c_max = math.ceil(plan.n_max / k_size)
        n_start = plan.n_max if plan.adaptive is None else min(plan.pilot_n, plan.n_max)
        c_plan = math.ceil(n_start / k_size)
        window = 2 * max(1, plan.workers)
        k = 0
        pending: dict[Ticket, tuple[int, float]] = {}
        done_chunks: dict[int, ChunkOutcome] = {}
        n_ok = n_f = 0
        target_reached: bool | None = None

        def progress() -> RunProgress:
            return RunProgress(len(done_chunks), c_plan, c_max, n_ok + n_f, n_f)

        def fail(reason: FailureReason, detail: str) -> CoordinatorResult:
            self._executor.abort()
            return CoordinatorResult(RunStatus.FAILED, reason, [], n_ok, n_f, c_plan, c_max, None, detail)

        self._publish(progress())
        while True:
            # Крок 2: подання чанків у вікні W = 2P
            while k < c_plan and len(pending) < window:
                m = min(k_size, plan.n_max - k * k_size)
                ticket = self._executor.submit(plan.task_factory(k, m))
                pending[ticket] = (k, self._clock())
                k += 1
            # Кроки 3, 7: усі заплановані чанки завершено -> A1.1
            if not pending:
                changed, reached, c_plan = plan_next(done_chunks, c_plan, c_max, k_size, plan.adaptive)
                if changed:
                    self._publish(progress())
                    continue
                target_reached = reached
                break
            finished = self._executor.wait_any(list(pending), self._wait_s)
            # Крок 4: скасування (EC-01)
            if cancel.is_set():
                self._executor.abort()
                return CoordinatorResult(RunStatus.CANCELLED, None, [], n_ok, n_f, c_plan, c_max, None,
                                         "cancelled by user")
            for ticket, outcome in finished:
                chunk_index, _ = pending.pop(ticket)
                # Крок 5: аварія робочого процесу (EC-02)
                if isinstance(outcome, ExecutorFailure):
                    return fail(outcome.reason, f"chunk {chunk_index}: {outcome.detail}")
                # Крок 6: агрегація за індексом
                done_chunks[chunk_index] = outcome
                n_ok += outcome.n_values - outcome.n_failed
                n_f += outcome.n_failed
                self._publish(progress())
                total = n_ok + n_f
                if total >= plan.early_check_n and n_f / total > plan.failure_threshold:
                    return fail(FailureReason.FAILURE_RATE_EXCEEDED,
                                f"failure rate {n_f / total:.4f} > {plan.failure_threshold}")
            # Крок 5: тайм-аут чанка (EC-03)
            now = self._clock()
            for chunk_index, submitted in pending.values():
                if now - submitted > plan.chunk_timeout_s:
                    return fail(FailureReason.CHUNK_TIMEOUT,
                                f"chunk {chunk_index} exceeded {plan.chunk_timeout_s} s")

        # Крок 8
        total = n_ok + n_f
        if total > 0 and n_f / total > plan.failure_threshold:
            return fail(FailureReason.FAILURE_RATE_EXCEEDED,
                        f"failure rate {n_f / total:.4f} > {plan.failure_threshold}")
        ordered = [done_chunks[i] for i in range(c_plan)]
        return CoordinatorResult(RunStatus.SUCCEEDED, None, ordered, n_ok, n_f, c_plan, c_max, target_reached)
