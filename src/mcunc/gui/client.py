"""EngineClient: клієнт JSON-RPC 2.0 процесу Compute Engine через stdio (IF-A, SRS-IF-03).

GUI запускає ядро дочірнім процесом (QProcess, анонімні канали). У зібраному застосунку
(PyInstaller) ядро — той самий виконуваний файл з аргументом ``--engine``.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

CALL_TIMEOUT_MS = 10_000
MAX_TIMEOUTS = 2  # два тайм-аути поспіль → перезапуск ядра (2_design.md, EF-02E)


@dataclass
class RpcError:
    message: str
    code: int = 0
    status: int = 0
    reason: str = ""
    fields: list[tuple[str, str]] = field(default_factory=list)

    def text(self) -> str:
        details = "; ".join(f"{f}: {d}" for f, d in self.fields)
        reason = f" [{self.reason}]" if self.reason else ""
        return f"{self.message}{reason}{' — ' + details if details else ''}"


def parse_error(err: dict[str, Any]) -> RpcError:
    data = err.get("data") or {}
    out = RpcError(message=str(err.get("message", "error")), code=int(err.get("code", 0)),
                   status=int(data.get("code", 0)) if isinstance(data, dict) else 0)
    for d in data.get("details", []) if isinstance(data, dict) else []:
        if str(d.get("@type", "")).endswith("ErrorInfo"):
            out.reason = str(d.get("reason", ""))
        for v in d.get("fieldViolations", []):
            out.fields.append((str(v.get("field", "")), str(v.get("description", ""))))
    return out


def engine_command(mode: str, profile: str, plugins_dir: str | None) -> tuple[str, list[str]]:
    args = ["--access-mode", mode, "--profile", profile]
    if plugins_dir:
        args += ["--plugins-dir", plugins_dir]
    if getattr(sys, "frozen", False):
        # Зібраний застосунок: ядро — консольний mcunc.exe з того самого каталогу. QProcess запускає
        # його без вікна консолі (CREATE_NO_WINDOW, коли в GUI немає консолі), а робочі процеси пулу
        # успадковують приховану консоль. Віконний виконуваний файл у ролі ядра (--engine) — запасний шлях.
        cli = Path(sys.executable).with_name("mcunc.exe" if sys.platform == "win32" else "mcunc")
        if cli.exists():
            return str(cli), [*args, "serve"]
        return sys.executable, ["--engine", *args, "serve"]
    exe = Path(sys.executable)
    if sys.platform == "win32" and exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        exe = exe.with_name("python.exe")  # той самий підхід для run_gui.bat (pythonw): ядро — консольний процес
    return str(exe), ["-m", "mcunc", *args, "serve"]


class EngineClient(QObject):
    ready = Signal(dict)
    run_event = Signal(dict)  # не «event»: ім'я збігалося б із віртуальним QObject.event()
    failed = Signal(str)
    crashed = Signal(str)

    def __init__(self, access_mode: str = "guest", parent: QObject | None = None, profile: str = "default",
                 plugins_dir: str | None = None) -> None:
        super().__init__(parent)
        self.mode = access_mode
        self.profile = profile
        self.plugins_dir = plugins_dir
        self._proc: QProcess | None = None
        self._buffer = b""
        self._next_id = 1
        self._pending: dict[int, tuple[Callable[[dict[str, Any]], None],
                                       Callable[[RpcError], None] | None, QTimer, str]] = {}
        self._stopping = False
        self._timeouts = 0
        self.info: dict[str, Any] = {}

    # ------------------------------------------------------------------ життєвий цикл

    def start(self) -> None:
        self._stopping = False
        self._buffer = b""
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        proc.readyReadStandardOutput.connect(self._on_stdout)
        proc.finished.connect(self._on_finished)
        self._proc = proc
        program, args = engine_command(self.mode, self.profile, self.plugins_dir)
        proc.start(program, args)
        self.call("GetEngineInfo", {}, self._on_info)

    def _on_info(self, info: dict[str, Any]) -> None:
        self.info = info
        self.ready.emit(info)

    def stop(self) -> None:
        self._stopping = True
        proc = self._proc
        if proc is not None and proc.state() != QProcess.ProcessState.NotRunning:
            proc.closeWriteChannel()
            if not proc.waitForFinished(15_000):
                proc.kill()
                proc.waitForFinished(2_000)
        for _, _, timer, _ in self._pending.values():
            timer.stop()
        self._pending.clear()

    def restart(self, mode: str | None = None, profile: str | None = None, plugins_dir: str | None = None) -> None:
        self.stop()
        if mode is not None:
            self.mode = mode
        if profile is not None:
            self.profile = profile
        if plugins_dir is not None:
            self.plugins_dir = plugins_dir or None
        self.start()

    def stderr_tail(self) -> str:
        if self._proc is None:
            return ""
        return bytes(self._proc.readAllStandardError().data()).decode(errors="replace")[-3000:]

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.state() == QProcess.ProcessState.Running

    def _on_finished(self, *_: object) -> None:
        for _cb, on_error, timer, method in list(self._pending.values()):
            timer.stop()
            if on_error is not None:
                on_error(RpcError(f"{method}: ядро завершилося"))
        self._pending.clear()
        if not self._stopping:
            self.crashed.emit(self.stderr_tail())

    # ------------------------------------------------------------------ виклики

    def call(self, method: str, params: dict[str, Any], on_result: Callable[[dict[str, Any]], None],
             on_error: Callable[[RpcError], None] | None = None) -> None:
        if self._proc is None:
            return
        rid = self._next_id
        self._next_id += 1
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._timeout(rid, method))
        timer.start(CALL_TIMEOUT_MS)
        self._pending[rid] = (on_result, on_error, timer, method)
        frame = json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}, ensure_ascii=False)
        self._proc.write(frame.encode("utf-8") + b"\n")

    def _timeout(self, rid: int, method: str) -> None:
        entry = self._pending.pop(rid, None)
        if entry is None:
            return
        err = RpcError(f"{method}: немає відповіді за 10 с")
        if entry[1] is not None:
            entry[1](err)
        else:
            self.failed.emit(err.text())
        self._timeouts += 1
        if self._timeouts >= MAX_TIMEOUTS and self._proc is not None:  # EF-02E: ядро не відповідає
            self._timeouts = 0
            self._proc.kill()

    def _on_stdout(self) -> None:
        assert self._proc is not None
        self._buffer += bytes(self._proc.readAllStandardOutput().data())
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            if not line.strip():
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                self.failed.emit(f"Некоректний кадр від ядра: {line[:120]!r}")
                continue
            if isinstance(msg, dict):
                self._dispatch(msg)

    def _dispatch(self, msg: dict[str, Any]) -> None:
        if msg.get("method") == "RunEvent":
            self.run_event.emit(msg.get("params", {}))
            return
        rid = msg.get("id")
        entry = self._pending.pop(rid, None) if isinstance(rid, int) else None
        if entry is None:
            return
        on_result, on_error, timer, _ = entry
        timer.stop()
        self._timeouts = 0
        if "error" in msg:
            err = parse_error(msg["error"])
            if on_error is not None:
                on_error(err)
            else:
                self.failed.emit(err.text())
        else:
            on_result(msg.get("result", {}))
