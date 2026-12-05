"""Middleware: RequestValidator → AccessPolicyGuard → CommandBus; GlobalErrorHandler (2.3.2, п. 2).

Ланцюг виконується однаково для RpcServer і CliController, тож відхилений запит не доходить
до use case незалежно від адаптера входу (Chain of Responsibility).
"""

from __future__ import annotations

import traceback
import uuid as uuidlib
from collections.abc import Callable
from typing import Any

import protovalidate
from google.protobuf import descriptor as pb_descriptor
from google.protobuf.message import Message

from mcunc.application.context import AccessMode
from mcunc.application.ports import LoggerPort
from mcunc.domain.distributions import cholesky_for, validate_distribution
from mcunc.domain.errors import FieldViolation, McuncError, StatusCode
from mcunc.v1 import compute_engine_pb2 as pb

SERVICE = pb.DESCRIPTOR.services_by_name["ComputeEngineService"]

# Вихідні поля, задані клієнтом, відхиляються (Mass Assignment, 2.4.2 п. 7; 2.5.6)
OUTPUT_ONLY_FIELDS: dict[str, tuple[str, ...]] = {
    "CreateExperiment": ("experiment.name", "experiment.frozen", "experiment.create_time", "experiment.update_time",
                         "experiment.delete_time", "experiment.etag"),
    "CreateRun": ("run.name", "run.status", "run.failure_reason", "run.progress", "run.target_reached",
                  "run.reproduces_run", "run.reproduction_match", "run.environment", "run.create_time",
                  "run.start_time", "run.end_time"),
}


def _path_string(violation: Any) -> str:
    parts: list[str] = []
    for el in violation.proto.field.elements:
        name = el.field_name
        which = el.WhichOneof("subscript") if el.DESCRIPTOR.oneofs_by_name.get("subscript") else None
        if which == "index":
            name += f"[{el.index}]"
        elif which is not None:
            name += f"[{getattr(el, which)}]"
        parts.append(name)
    return ".".join(parts)


def _is_set(msg: Message, path: str) -> bool:
    *parents, leaf = path.split(".")
    cur: Any = msg
    for part in parents:
        if not cur.HasField(part):
            return False
        cur = getattr(cur, part)
    fd = cur.DESCRIPTOR.fields_by_name[leaf]
    if fd.message_type is not None or fd.has_presence:
        return bool(cur.HasField(leaf))
    return bool(getattr(cur, leaf) != fd.default_value)


class RequestValidator:
    def __init__(self, max_workers: int, logger: LoggerPort, distributions: Any = None) -> None:
        self._max_workers = max_workers
        self._logger = logger
        self._distributions = distributions

    def validate(self, method: str, request: Message) -> None:
        violations: list[FieldViolation] = []
        try:
            protovalidate.validate(request)
        except protovalidate.ValidationError as exc:
            for v in exc.violations:
                violations.append(FieldViolation(_path_string(v) or v.proto.rule_id, v.proto.message))
        except protovalidate.CompilationError as exc:  # pragma: no cover - дефект контракту
            raise McuncError(StatusCode.INTERNAL, "VALIDATION_RULES_INVALID", str(exc)) from exc
        for path in OUTPUT_ONLY_FIELDS.get(method, ()):
            if _is_set(request, path):
                violations.append(FieldViolation(path, "output-only field"))
        if violations:
            self._reject(method, violations)
        self._server_checks(method, request)

    def _reject(self, method: str, violations: list[FieldViolation], reason: str = "FIELD_VIOLATION") -> None:
        self._logger.security("VALIDATION_FAILED", method=method, fields=[v.field for v in violations])
        raise McuncError(StatusCode.INVALID_ARGUMENT, reason, "request validation failed",
                         field_violations=tuple(violations))

    def _server_checks(self, method: str, request: Message) -> None:
        from mcunc.application.mapping import experiment_from_proto

        try:
            if method == "CreateRun" and request.run.workers > self._max_workers:  # type: ignore[attr-defined]
                raise McuncError(StatusCode.INVALID_ARGUMENT, "WORKERS_EXCEED_LIMIT", "request validation failed",
                                 field_violations=(FieldViolation(
                                     "run.workers", f"workers must not exceed max_workers = {self._max_workers}"),))
            if method == "CreateExperiment":
                config = experiment_from_proto(request.experiment)  # type: ignore[attr-defined]
                for pos, q in enumerate(config.inputs):
                    if q.distribution is not None:
                        validate_distribution(q.distribution, f"experiment.inputs[{pos}].distribution",
                                              self._distributions)
                cholesky_for(config.inputs, config.correlations)
        except McuncError as exc:
            self._logger.security("VALIDATION_FAILED", method=method,
                                  fields=[v.field for v in exc.field_violations])
            raise


class AccessPolicyGuard:
    """Контроль доступу за опцією методу ``required_access_mode``, default deny (2.4.2 п. 5)."""

    def __init__(self, mode: AccessMode, logger: LoggerPort,
                 service: pb_descriptor.ServiceDescriptor = SERVICE) -> None:
        self._mode = mode
        self._logger = logger
        self._required: dict[str, int] = {}
        for m in service.methods:
            opts = m.GetOptions()
            if not opts.HasExtension(pb.required_access_mode):
                raise RuntimeError(f"RPC {m.name} has no required_access_mode option: start refused")
            self._required[m.name] = int(opts.Extensions[pb.required_access_mode])

    @property
    def methods(self) -> tuple[str, ...]:
        return tuple(self._required)

    def check(self, method: str) -> None:
        required = self._required.get(method)
        if required is None:
            raise McuncError(StatusCode.UNIMPLEMENTED, "METHOD_NOT_FOUND", f"unknown method {method}")
        if int(self._mode) < required:
            self._logger.security("ACCESS_DENIED", method=method, mode=self._mode.name)
            raise McuncError(StatusCode.PERMISSION_DENIED, "ACCESS_MODE_INSUFFICIENT",
                             f"{method} requires ACCESS_MODE_{AccessMode(required).name}",
                             metadata={"required": AccessMode(required).name, "current": self._mode.name})


class CommandBus:
    """Command + Mediator: один обробник на метод контракту."""

    def __init__(self) -> None:
        self._handlers: dict[str, Callable[[Message], Any]] = {}

    def register(self, method: str, handler: Callable[[Message], Any]) -> None:
        self._handlers[method] = handler

    @property
    def methods(self) -> tuple[str, ...]:
        return tuple(self._handlers)

    def dispatch(self, method: str, request: Message) -> Any:
        handler = self._handlers.get(method)
        if handler is None:
            raise McuncError(StatusCode.UNIMPLEMENTED, "METHOD_NOT_FOUND", f"no handler for {method}")
        return handler(request)


class RequestPipeline:
    def __init__(self, validator: RequestValidator, guard: AccessPolicyGuard, bus: CommandBus) -> None:
        missing = set(guard.methods) - set(bus.methods)
        if missing:
            raise RuntimeError(f"RPC without handler: {sorted(missing)}")
        self._validator = validator
        self._guard = guard
        self._bus = bus

    def call(self, method: str, request: Message) -> Any:
        self._validator.validate(method, request)
        self._guard.check(method)
        return self._bus.dispatch(method, request)


# ---------------------------------------------------------------------------------------------
# GlobalErrorHandler
# ---------------------------------------------------------------------------------------------

EXIT_OK = 0
EXIT_INVALID = 2
EXIT_RUN_FAILED = 3
EXIT_PRECONDITION = 4
EXIT_USAGE_STDIN = 64
EXIT_INTERNAL = 70


class GlobalErrorHandler:
    """Відображає винятки на google.rpc.Status (JSON-RPC) і коди завершення CLI; stack trace
    у відповідь не потрапляє, лише в журнал."""

    def __init__(self, logger: LoggerPort) -> None:
        self._logger = logger

    def normalize(self, exc: BaseException, method: str = "") -> McuncError:
        if isinstance(exc, McuncError):
            return exc
        error_id = str(uuidlib.uuid4())
        self._logger.error("INTERNAL_ERROR", method=method, error_id=error_id,
                           exception=f"{type(exc).__name__}: {exc}",
                           traceback="".join(traceback.format_exception(exc))[-4000:])
        return McuncError(StatusCode.INTERNAL, "INTERNAL", "internal error", metadata={"errorId": error_id})

    @staticmethod
    def rpc_error(err: McuncError) -> dict[str, Any]:
        details: list[dict[str, Any]] = []
        if err.field_violations:
            details.append({"@type": "type.googleapis.com/google.rpc.BadRequest",
                            "fieldViolations": [{"field": v.field, "description": v.description}
                                                for v in err.field_violations]})
        info: dict[str, Any] = {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": err.reason,
                                "domain": "mcunc"}
        if err.metadata:
            info["metadata"] = dict(err.metadata)
        details.append(info)
        if err.retry_delay_s is not None:
            details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo",
                            "retryDelay": f"{err.retry_delay_s:g}s"})
        code = -32602 if err.code == StatusCode.INVALID_ARGUMENT else -32000
        return {"code": code, "message": f"{err.code.name}: {err.message}",
                "data": {"code": int(err.code), "message": err.message, "details": details}}

    @staticmethod
    def exit_code(err: McuncError) -> int:
        if err.code == StatusCode.INVALID_ARGUMENT:
            return EXIT_INVALID
        if err.code in (StatusCode.NOT_FOUND, StatusCode.FAILED_PRECONDITION, StatusCode.PERMISSION_DENIED,
                        StatusCode.ALREADY_EXISTS, StatusCode.ABORTED, StatusCode.RESOURCE_EXHAUSTED):
            return EXIT_PRECONDITION
        return EXIT_INTERNAL
