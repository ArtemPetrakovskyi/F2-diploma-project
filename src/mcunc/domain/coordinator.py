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


@dataclass
class _RunState:
    """Стан алгоритму A1 для одного запуску: план чанків, вікно поданих, агреговані результати."""

    plan: CoordinatorPlan
    c_plan: int
    c_max: int
    k: int = 0
    pending: dict[Ticket, tuple[int, float]] = field(default_factory=dict)
    done: dict[int, ChunkOutcome] = field(default_factory=dict)
    n_ok: int = 0
    n_f: int = 0

    @classmethod
    def start(cls, plan: CoordinatorPlan) -> _RunState:
        n_start = plan.n_max if plan.adaptive is None else min(plan.pilot_n, plan.n_max)
        return cls(plan, math.ceil(n_start / plan.chunk_size), math.ceil(plan.n_max / plan.chunk_size))

    def progress(self) -> RunProgress:
        return RunProgress(len(self.done), self.c_plan, self.c_max, self.n_ok + self.n_f, self.n_f)

    def result(self, status: RunStatus, reason: FailureReason | None = None, detail: str = "") -> CoordinatorResult:
        return CoordinatorResult(status, reason, [], self.n_ok, self.n_f, self.c_plan, self.c_max, None, detail)

    def failure_rate_exceeded(self, min_total: int) -> str | None:
        total = self.n_ok + self.n_f
        if total >= min_total and total > 0 and self.n_f / total > self.plan.failure_threshold:
            return f"failure rate {self.n_f / total:.4f} > {self.plan.failure_threshold}"
        return None

    def overdue_chunk(self, now: float) -> int | None:
        for chunk_index, submitted in self.pending.values():
            if now - submitted > self.plan.chunk_timeout_s:
                return chunk_index
        return None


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

    def _fail(self, st: _RunState, reason: FailureReason, detail: str) -> CoordinatorResult:
        self._executor.abort()
        return st.result(RunStatus.FAILED, reason, detail)

    def _submit_window(self, st: _RunState) -> None:
        """Крок 2: подання чанків, доки в роботі менше W = 2P."""
        window = 2 * max(1, st.plan.workers)
        while st.k < st.c_plan and len(st.pending) < window:
            m = min(st.plan.chunk_size, st.plan.n_max - st.k * st.plan.chunk_size)
            st.pending[self._executor.submit(st.plan.task_factory(st.k, m))] = (st.k, self._clock())
            st.k += 1

    def _collect(self, st: _RunState, finished: list[tuple[Ticket, ChunkOutcome | ExecutorFailure]]
                 ) -> CoordinatorResult | None:
        """Кроки 5–6: аварія робочого процесу (EC-02), агрегація за індексом, рання перевірка φ."""
        for ticket, outcome in finished:
            chunk_index, _ = st.pending.pop(ticket)
            if isinstance(outcome, ExecutorFailure):
                return self._fail(st, outcome.reason, f"chunk {chunk_index}: {outcome.detail}")
            st.done[chunk_index] = outcome
            st.n_ok += outcome.n_values - outcome.n_failed
            st.n_f += outcome.n_failed
            self._publish(st.progress())
            exceeded = st.failure_rate_exceeded(st.plan.early_check_n)
            if exceeded:
                return self._fail(st, FailureReason.FAILURE_RATE_EXCEEDED, exceeded)
        return None

    def run(self, plan: CoordinatorPlan, cancel: CancelToken) -> CoordinatorResult:
        st = _RunState.start(plan)
        target_reached: bool | None = None
        self._publish(st.progress())
        while True:
            self._submit_window(st)
            # Кроки 3, 7: усі заплановані чанки завершено -> A1.1
            if not st.pending:
                changed, target_reached, st.c_plan = plan_next(st.done, st.c_plan, st.c_max, plan.chunk_size,
                                                               plan.adaptive)
                if not changed:
                    break
                self._publish(st.progress())
                continue
            finished = self._executor.wait_any(list(st.pending), self._wait_s)
            if cancel.is_set():  # Крок 4: скасування (EC-01)
                self._executor.abort()
                return st.result(RunStatus.CANCELLED, None, "cancelled by user")
            failed = self._collect(st, finished)
            if failed is not None:
                return failed
            overdue = st.overdue_chunk(self._clock())  # Крок 5: тайм-аут чанка (EC-03)
            if overdue is not None:
                return self._fail(st, FailureReason.CHUNK_TIMEOUT,
                                  f"chunk {overdue} exceeded {plan.chunk_timeout_s} s")
        exceeded = st.failure_rate_exceeded(0)  # Крок 8
        if exceeded:
            return self._fail(st, FailureReason.FAILURE_RATE_EXCEEDED, exceeded)
        ordered = [st.done[i] for i in range(st.c_plan)]
        return CoordinatorResult(RunStatus.SUCCEEDED, None, ordered, st.n_ok, st.n_f, st.c_plan, st.c_max,
                                 target_reached)
