"""Точка входу робочого процесу Simulation Worker Pool (IF-B, ChunkExecutorService.ExecuteChunk).

Між процесами передаються лише байти protobuf (``SerializeToString``); Python-об'єкти моделей
і замикання через межу процесів не передаються (2.4.2, п. 3). Ініціалізатор прив'язує життя
процесу до Compute Engine і завантажує плагіни з перевіркою SHA-256 за allow-list
(SRS-NFR-SEC-04).

Прив'язка до батьківського процесу — сторожовий потік, що щосекунди перевіряє, чи живий
Compute Engine. ``PR_SET_PDEATHSIG`` (2.3.2) не застосовано: у Linux сигнал надходить при
завершенні *потоку*, що створив процес, а пул створюється в потоці запуску, тож після першого
запуску робочі процеси гинули б і другий запуск завершувався б BrokenProcessPool.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import protovalidate
import psutil

from mcunc.application.mapping import outcome_to_proto, task_from_proto
from mcunc.bootstrap.plugins import load_plugins
from mcunc.domain.chunks import compute_chunk
from mcunc.domain.errors import PluginError
from mcunc.domain.registry import PluginRegistry
from mcunc.v1 import chunk_executor_pb2 as cpb

_REGISTRY: PluginRegistry | None = None


PARENT_CHECK_S = 1.0


def _watch_parent(parent_pid: int) -> None:
    while True:
        time.sleep(PARENT_CHECK_S)
        if os.getppid() != parent_pid or not psutil.pid_exists(parent_pid):
            os._exit(0)  # Compute Engine завершився: осиротілих процесів не лишається (SRS-NFR-RES-02)


def _bind_to_parent(parent_pid: int | None) -> None:
    # PID ядра передається з батьківського процесу: якщо ядро загинуло ще під час старту
    # робочого процесу, os.getppid() уже вказуватиме на init і перевірка спрацює одразу
    parent = parent_pid if parent_pid is not None else os.getppid()
    threading.Thread(target=_watch_parent, args=(parent,), name="parent-watchdog", daemon=True).start()


def init_worker(plugin_dir: str | None, parent_pid: int | None = None) -> None:
    """Ініціалізатор ProcessPoolExecutor."""
    global _REGISTRY
    _hang_trace()
    _bind_to_parent(parent_pid)
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    registry = PluginRegistry.with_builtins()
    load_plugins(Path(plugin_dir) if plugin_dir else None, registry)
    _REGISTRY = registry


def _hang_trace() -> None:
    """MCUNC_TRACE_HANG=<с>: стеки потоків робочого процесу у файл (діагностика димового тесту)."""
    seconds = os.environ.get("MCUNC_TRACE_HANG")
    home = os.environ.get("MCUNC_HOME")
    if not seconds or not home:
        return
    import faulthandler

    folder = Path(home) / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    trace = open(folder / f"hang-worker-{os.getpid()}.txt", "w", encoding="utf-8")  # noqa: SIM115 - до виходу
    faulthandler.dump_traceback_later(float(seconds), repeat=False, file=trace)


def registry() -> PluginRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = PluginRegistry.with_builtins()
    return _REGISTRY


def execute_chunk_bytes(request: bytes, reg: PluginRegistry | None = None) -> bytes:
    """ExecuteChunk: байти ExecuteChunkRequest -> байти ExecuteChunkResponse."""
    msg = cpb.ExecuteChunkRequest.FromString(request)
    protovalidate.validate(msg)
    task = task_from_proto(msg)
    reg = reg if reg is not None else registry()
    entry = reg.model(task.model_code)
    expected = entry.plugin_sha256 or ""
    if task.plugin_sha256 != expected:
        raise PluginError(task.model_code, "PLUGIN_SHA_MISMATCH",
                          f"worker has sha256 '{expected}', request requires '{task.plugin_sha256}'")
    if entry.model.version != task.model_version:
        raise PluginError(task.model_code, "MODEL_VERSION_MISMATCH",
                          f"worker has version {entry.model.version}, request requires {task.model_version}")
    data: bytes = outcome_to_proto(compute_chunk(task, reg)).SerializeToString()
    return data
