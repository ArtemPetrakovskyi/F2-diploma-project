"""Модель помилок застосунку (2.5.1, «Модель помилок»).

Винятки домену і прикладного шару несуть канонічний код gRPC і ``ErrorInfo.reason``;
``GlobalErrorHandler`` перетворює їх на ``google.rpc.Status`` (JSON-RPC) або на код завершення CLI.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import IntEnum


class StatusCode(IntEnum):
    """Канонічні коди google.rpc.Code."""

    OK = 0
    CANCELLED = 1
    UNKNOWN = 2
    INVALID_ARGUMENT = 3
    DEADLINE_EXCEEDED = 4
    NOT_FOUND = 5
    ALREADY_EXISTS = 6
    PERMISSION_DENIED = 7
    RESOURCE_EXHAUSTED = 8
    FAILED_PRECONDITION = 9
    ABORTED = 10
    OUT_OF_RANGE = 11
    UNIMPLEMENTED = 12
    INTERNAL = 13
    UNAVAILABLE = 14


@dataclass(frozen=True)
class FieldViolation:
    """Порушення правила поля (google.rpc.BadRequest.FieldViolation)."""

    field: str
    description: str


@dataclass
class McuncError(Exception):
    """Помилка застосунку з канонічним кодом і причиною (ErrorInfo.reason)."""

    code: StatusCode
    reason: str
    message: str
    field_violations: Sequence[FieldViolation] = field(default_factory=tuple)
    metadata: Mapping[str, str] = field(default_factory=dict)
    retry_delay_s: float | None = None

    def __post_init__(self) -> None:
        super().__init__(f"{self.code.name}: {self.reason}: {self.message}")

    def __str__(self) -> str:
        return f"{self.code.name}: {self.reason}: {self.message}"


def invalid_argument(
    field_path: str, description: str, reason: str = "FIELD_VIOLATION", **metadata: str
) -> McuncError:
    return McuncError(
        StatusCode.INVALID_ARGUMENT,
        reason,
        "request validation failed",
        field_violations=(FieldViolation(field_path, description),),
        metadata=metadata,
    )


def not_found(resource: str) -> McuncError:
    return McuncError(StatusCode.NOT_FOUND, "RESOURCE_NOT_FOUND", f"resource not found: {resource}",
                      metadata={"resource": resource})


def failed_precondition(reason: str, message: str, **metadata: str) -> McuncError:
    return McuncError(StatusCode.FAILED_PRECONDITION, reason, message, metadata=metadata)


def resource_exhausted(reason: str, message: str, retry_delay_s: float | None = None) -> McuncError:
    return McuncError(StatusCode.RESOURCE_EXHAUSTED, reason, message, retry_delay_s=retry_delay_s)


class PluginError(Exception):
    """Плагін відхилено (SRS-FUN-12, SRS-FUN-13, SRS-NFR-SEC-04)."""

    def __init__(self, plugin: str, reason: str, detail: str) -> None:
        self.plugin = plugin
        self.reason = reason
        self.detail = detail
        super().__init__(f"plugin '{plugin}' rejected ({reason}): {detail}")
