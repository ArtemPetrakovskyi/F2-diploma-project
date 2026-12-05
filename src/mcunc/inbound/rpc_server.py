"""RpcServer: JSON-RPC 2.0 через stdio (IF-A, SRS-IF-03; 2.3.2 п. 1; 2.5.6).

Кадрування — один об'єкт JSON на рядок UTF-8 (≤ 16 МіБ). Відхиляються: глибина JSON понад 32,
дублікати ключів, токени NaN / Infinity, невідомі поля ProtoJSON. Потік читання ставить запити
в чергу (≤ 32 непрочитаних); один потік команд обробляє їх послідовно; окремий потік запису
надсилає відповіді, а потік нотифікацій — події ``RunEvent`` не частіше 10 разів на секунду.
"""

from __future__ import annotations

import json
import os
import queue
import stat
import sys
import threading
import time
from collections.abc import Callable
from typing import IO, Any

from google.protobuf import json_format
from google.protobuf.message import Message

from mcunc.application.mapping import enum, progress_to_proto, timestamp
from mcunc.application.progress import RunEvent, Subscription
from mcunc.bootstrap.composition import Engine
from mcunc.domain.errors import McuncError, StatusCode
from mcunc.middleware.pipeline import SERVICE
from mcunc.v1 import compute_engine_pb2 as pb

MAX_FRAME = 16 * 1024 * 1024
MAX_DEPTH = 32
MAX_PENDING = 32
NOTIFY_INTERVAL_S = 0.1

_SYMBOLS = {m.name: m for m in SERVICE.methods}


class _JsonRejected(ValueError):
    pass


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise _JsonRejected(f"duplicate key '{key}'")
        out[key] = value
    return out


def _reject_constant(name: str) -> Any:
    raise _JsonRejected(f"token {name} is not allowed")


def _depth(obj: Any) -> int:
    depth, stack = 0, [(obj, 1)]
    while stack:
        cur, d = stack.pop()
        depth = max(depth, d)
        if d > MAX_DEPTH:
            return d
        if isinstance(cur, dict):
            stack.extend((v, d + 1) for v in cur.values())
        elif isinstance(cur, list):
            stack.extend((v, d + 1) for v in cur)
    return depth


def parse_frame(line: bytes) -> Any:
    try:
        text = line.decode("utf-8")
        obj = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, _JsonRejected, RecursionError) as exc:
        raise _JsonRejected(str(exc)) from exc
    if _depth(obj) > MAX_DEPTH:
        raise _JsonRejected("json nesting depth exceeds 32")
    return obj


class PollingPipeReader:
    """Читання stdin у Windows без блокувального ReadFile: PeekNamedPipe + os.read.

    У Windows породження процесу (CreateProcess) під час синхронного ReadFile на каналі stdin
    в іншому потоці завершувало читання як кінець потоку (EOF), і ядро виходило після першого
    створення пулу робочих процесів. Опитування доступних байтів не тримає ReadFile відкритим.
    """

    POLL_S = 0.005

    def __init__(self, fd: int) -> None:
        import _winapi  # type: ignore[import-not-found]
        import msvcrt

        self._winapi: Any = _winapi
        self._fd = fd
        self._handle = msvcrt.get_osfhandle(fd)  # type: ignore[attr-defined]
        self._buf = b""
        self._eof = False

    def readline(self, limit: int = -1) -> bytes:
        limit = limit if limit > 0 else MAX_FRAME + 1
        while True:
            nl = self._buf.find(b"\n", 0, limit)
            if nl >= 0:
                line, self._buf = self._buf[: nl + 1], self._buf[nl + 1:]
                return line
            if len(self._buf) >= limit or self._eof:
                line, self._buf = self._buf[:limit], self._buf[limit:]
                return line
            try:
                available, _ = self._winapi.PeekNamedPipe(self._handle)
            except (BrokenPipeError, OSError):
                self._eof = True
                continue
            if available == 0:
                time.sleep(self.POLL_S)
                continue
            self._buf += os.read(self._fd, min(available, 1 << 20))


def stdin_is_pipe(stream: IO[bytes] | None = None) -> bool:
    """Походження запиту: stdin має бути анонімним pipe батьківського процесу (2.5.6)."""
    fd = (stream or sys.stdin.buffer).fileno()
    if sys.platform == "win32":
        import ctypes
        import msvcrt

        handle = msvcrt.get_osfhandle(fd)
        file_type_pipe = 3
        return bool(ctypes.windll.kernel32.GetFileType(handle) == file_type_pipe)  # type: ignore[attr-defined]
    return stat.S_ISFIFO(os.fstat(fd).st_mode)


def _error(id_: Any, code: int, message: str, reason: str | None = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if reason:
        err["data"] = {"code": int(StatusCode.INVALID_ARGUMENT), "message": message,
                       "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason,
                                    "domain": "mcunc"}]}
    return {"jsonrpc": "2.0", "id": id_, "error": err}


def event_to_dict(event: RunEvent) -> dict[str, Any]:
    msg = pb.RunEvent(run=event.run, status=enum(event.status))
    progress_to_proto(event.progress, msg.progress)
    ts = timestamp(event.event_time)
    if ts is not None:
        msg.event_time.CopyFrom(ts)
    result: dict[str, Any] = json_format.MessageToDict(msg)
    return result


def _envelope_error(obj: object) -> dict[str, Any] | None:
    """Конверт JSON-RPC 2.0: об'єкт з jsonrpc = "2.0", рядком method і допустимим id (або без id)."""
    if not isinstance(obj, dict) or obj.get("jsonrpc") != "2.0" or not isinstance(obj.get("method"), str):
        id_ = obj.get("id") if isinstance(obj, dict) and _valid_id(obj.get("id")) else None
        return _error(id_, -32600, "Invalid Request")
    if "id" in obj and not _valid_id(obj["id"]):
        return _error(None, -32600, "Invalid Request: bad id")
    return None


class RpcServer:
    def __init__(self, engine: Engine, write: Callable[[bytes], None]) -> None:
        self._engine = engine
        self._write_raw = write
        self._write_lock = threading.Lock()
        self._requests: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=MAX_PENDING)
        self._subs: list[Subscription] = []
        self._subs_lock = threading.Lock()
        self._stop = threading.Event()

    # ------------------------------------------------------------------ вивід

    def send(self, obj: dict[str, Any]) -> None:
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(data) > MAX_FRAME:
            obj = _error(obj.get("id"), -32603, "response exceeds 16 MiB", "MESSAGE_TOO_LARGE")
            data = json.dumps(obj).encode("utf-8")
        with self._write_lock:
            self._write_raw(data + b"\n")

    # ------------------------------------------------------------------ обробка одного кадру

    def handle_line(self, line: bytes) -> dict[str, Any] | None:
        """Повна обробка кадру в поточному потоці (використовується і в тестах ROB-01)."""
        request = self.preprocess(line)
        if request is None or "error" in request:
            return request
        return self.execute(request)

    def preprocess(self, line: bytes) -> dict[str, Any] | None:
        """Розбір кадру; повертає запит або готову відповідь з помилкою протоколу."""
        if len(line) > MAX_FRAME:
            return _error(None, -32600, "Invalid Request: frame exceeds 16 MiB", "MESSAGE_TOO_LARGE")
        try:
            obj = parse_frame(line)
        except _JsonRejected as exc:
            return _error(None, -32700, f"Parse error: {exc}")
        invalid = _envelope_error(obj)
        if invalid is not None:
            return invalid
        params = obj.get("params", {})
        if not isinstance(params, dict):
            return _error(obj.get("id"), -32602, "Invalid params: by-name object expected")
        return {"id": obj.get("id"), "method": obj["method"], "params": params, "notify": "id" not in obj}

    def execute(self, req: dict[str, Any]) -> dict[str, Any] | None:
        id_, method = req["id"], req["method"]
        md = _SYMBOLS.get(method)
        if md is None:
            return None if req["notify"] else _error(id_, -32601, f"Method not found: {method}")
        engine = self._engine
        try:
            message = pb.DESCRIPTOR.message_types_by_name[md.input_type.name]
            request = _message_class(message.name)()
            try:
                json_format.ParseDict(req["params"], request, ignore_unknown_fields=False)
            except (json_format.ParseError, ValueError, TypeError, OverflowError, RecursionError) as exc:
                raise McuncError(StatusCode.INVALID_ARGUMENT, "INVALID_PARAMS", f"invalid params: {exc}"[:500]) from exc
            result = engine.pipeline.call(method, request)
            if isinstance(result, Subscription):
                with self._subs_lock:
                    self._subs.append(result)
                payload: dict[str, Any] = {}
            else:
                payload = json_format.MessageToDict(result) if isinstance(result, Message) else {}
        except Exception as exc:
            err = engine.errors.normalize(exc, method)
            return None if req["notify"] else {"jsonrpc": "2.0", "id": id_, "error": engine.errors.rpc_error(err)}
        return None if req["notify"] else {"jsonrpc": "2.0", "id": id_, "result": payload}

    # ------------------------------------------------------------------ потоки

    def _command_loop(self) -> None:
        while True:
            req = self._requests.get()
            if req is None:
                return
            response = self.execute(req)
            if response is not None:
                self.send(response)

    def _notify_loop(self) -> None:
        while not self._stop.wait(NOTIFY_INTERVAL_S):
            with self._subs_lock:
                subs = list(self._subs)
            for sub in subs:
                event = sub.take()
                if event is not None:
                    self.send({"jsonrpc": "2.0", "method": "RunEvent", "params": event_to_dict(event)})
                if sub.finished:
                    with self._subs_lock:
                        if sub in self._subs:
                            self._subs.remove(sub)

    def _read_frame(self, stdin: IO[bytes]) -> bytes | None:
        """Наступний кадр; None — кінець потоку. Завеликий кадр відкидається з помилкою −32600."""
        logger = self._engine.ctx.logger
        while True:
            try:
                line = stdin.readline(MAX_FRAME + 1)
            except (OSError, ValueError) as exc:
                logger.error("RPC_STDIN_ERROR", exception=f"{type(exc).__name__}: {exc}")
                raise
            if not line:
                logger.info("RPC_STDIN_EOF")
                return None
            if len(line) > MAX_FRAME and not line.endswith(b"\n"):
                while True:  # відкидаємо решту завеликого кадру
                    rest = stdin.readline(MAX_FRAME)
                    if not rest or rest.endswith(b"\n"):
                        break
                self.send(_error(None, -32600, "Invalid Request: frame exceeds 16 MiB", "MESSAGE_TOO_LARGE"))
                continue
            if line.strip():
                return line.rstrip(b"\r\n")

    def _enqueue(self, line: bytes) -> None:
        req = self.preprocess(line)
        if req is None:
            return
        if "error" in req:
            self.send(req)
            return
        try:
            self._requests.put_nowait(req)
        except queue.Full:
            err = McuncError(StatusCode.RESOURCE_EXHAUSTED, "TOO_MANY_PENDING_REQUESTS",
                             "more than 32 pending requests", retry_delay_s=1.0)
            if not req["notify"]:
                self.send({"jsonrpc": "2.0", "id": req["id"], "error": self._engine.errors.rpc_error(err)})

    def serve(self, stdin: IO[bytes]) -> None:
        # Пул робочих процесів створюється до початку читання stdin (ADR-001, рішення 6: один пул
        # на сеанс), щоб породження процесів не збігалося з блокувальним читанням каналу
        warm_up = getattr(self._engine.ctx.executor, "warm_up", None)
        if callable(warm_up):
            warm_up()
        pids: list[int] = getattr(self._engine.ctx.executor, "worker_pids", lambda: [])()
        self._engine.ctx.logger.info("RPC_SERVING", workers=len(pids))
        commands = threading.Thread(target=self._command_loop, name="rpc-commands", daemon=True)
        notifier = threading.Thread(target=self._notify_loop, name="rpc-notify", daemon=True)
        commands.start()
        notifier.start()
        try:
            while (line := self._read_frame(stdin)) is not None:
                self._enqueue(line)
        finally:
            self._requests.put(None)
            commands.join(30)
            self._engine.services.runs.cancel_all()
            self._stop.wait(2 * NOTIFY_INTERVAL_S)
            self._stop.set()
            notifier.join(5)


def _valid_id(value: Any) -> bool:
    return value is None or isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool))


def _message_class(name: str) -> type[Message]:
    cls = getattr(pb, name)
    assert isinstance(cls, type)
    return cls
