"""StructuredLogger: журнал JSON Lines (structlog) з ротацією 10 МіБ × 5 (SRS-FUN-61, SRS-NFR-OBS-01).

Кожен запис містить ``timestamp`` (ISO 8601, UTC), ``level`` і ``event``; записи запуску —
також ``run_id``, ``seed``, ``N``, ``model``, ``duration``. JSONRenderer екранує CR/LF, тож
підробити рядок журналу неможливо (2.4.2, п. 13). Тіла запитів і значення вхідних величин
у журнал не записуються.
"""

from __future__ import annotations

import logging
import logging.handlers
import threading
import uuid
from pathlib import Path
from typing import Any

import structlog

ROTATE_BYTES = 10 * 1024 * 1024
ROTATE_COUNT = 5


class StructuredLogger:
    def __init__(self, path: str | None) -> None:
        self._lock = threading.Lock()
        name = f"mcunc.engine.{uuid.uuid4().hex[:8]}"
        std = logging.getLogger(name)
        std.propagate = False
        std.setLevel(logging.INFO)
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            handler: logging.Handler = logging.handlers.RotatingFileHandler(
                path, maxBytes=ROTATE_BYTES, backupCount=ROTATE_COUNT, encoding="utf-8")
        else:
            handler = logging.NullHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        std.addHandler(handler)
        self._handler = handler
        self._std = std
        self.path = path
        self._log = structlog.wrap_logger(
            std,
            processors=[
                structlog.processors.add_log_level,
                structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
                structlog.processors.JSONRenderer(sort_keys=True),
            ],
            wrapper_class=structlog.BoundLogger,
            cache_logger_on_first_use=True,
        )

    def _emit(self, level: str, event: str, fields: dict[str, Any]) -> None:
        with self._lock:
            getattr(self._log, level)(event, **fields)

    def info(self, event: str, **fields: Any) -> None:
        self._emit("info", event, fields)

    def warning(self, event: str, **fields: Any) -> None:
        self._emit("warning", event, fields)

    def error(self, event: str, **fields: Any) -> None:
        self._emit("error", event, fields)

    def security(self, event: str, **fields: Any) -> None:
        fields.setdefault("run_id", None)
        self._emit("warning", event, {"category": "security", **fields})

    def close(self) -> None:
        self._handler.close()
        self._std.removeHandler(self._handler)
