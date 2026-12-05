"""ProgressPublisher: Observer з обмеженою чергою (2.1.2; DF-02; SRS-FUN-25).

Черга кожного підписника містить одну подію: нова проміжна подія замінює попередню, тож
повільний споживач (GUI) не гальмує координатор. Термінальна подія (SUCCEEDED, FAILED,
CANCELLED) не перезаписується і доставляється завжди. На один запуск — не більше 4 підписників.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from mcunc.domain.errors import resource_exhausted
from mcunc.domain.types import RunProgress, RunStatus

MAX_SUBSCRIBERS = 4


@dataclass(frozen=True)
class RunEvent:
    run: str
    status: RunStatus
    progress: RunProgress
    event_time: str

    @property
    def terminal(self) -> bool:
        return self.status.terminal


class Subscription:
    def __init__(self, run: str, publisher: ProgressPublisher) -> None:
        self.run = run
        self._publisher = publisher
        self._cond = threading.Condition()
        self._latest: RunEvent | None = None
        self._terminal: RunEvent | None = None
        self._finished = False

    def offer(self, event: RunEvent) -> None:
        with self._cond:
            if self._terminal is not None:
                return
            if event.terminal:
                self._terminal = event
            else:
                self._latest = event
            self._cond.notify_all()

    def take(self, timeout: float = 0.0) -> RunEvent | None:
        """Повертає останню проміжну подію, а після неї — термінальну."""
        with self._cond:
            if self._latest is None and self._terminal is None and timeout > 0 and not self._finished:
                self._cond.wait(timeout)
            if self._latest is not None:
                event, self._latest = self._latest, None
                return event
            if self._terminal is not None and not self._finished:
                self._finished = True
                event = self._terminal
                self._publisher.unsubscribe(self)
                return event
            return None

    @property
    def finished(self) -> bool:
        return self._finished

    def close(self) -> None:
        with self._cond:
            self._finished = True
            self._cond.notify_all()
        self._publisher.unsubscribe(self)


class ProgressPublisher:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[str, list[Subscription]] = {}
        self._last: dict[str, RunEvent] = {}

    def subscribe(self, run: str) -> Subscription:
        with self._lock:
            subs = self._subs.setdefault(run, [])
            if len(subs) >= MAX_SUBSCRIBERS:
                raise resource_exhausted("TOO_MANY_SUBSCRIBERS", f"more than {MAX_SUBSCRIBERS} subscribers")
            sub = Subscription(run, self)
            subs.append(sub)
            last = self._last.get(run)
        if last is not None:
            sub.offer(last)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            subs = self._subs.get(sub.run, [])
            if sub in subs:
                subs.remove(sub)

    def publish(self, event: RunEvent) -> None:
        with self._lock:
            self._last[event.run] = event
            subs = list(self._subs.get(event.run, []))
        for sub in subs:
            sub.offer(event)

    def last(self, run: str) -> RunEvent | None:
        with self._lock:
            return self._last.get(run)
