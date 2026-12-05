"""PluginRegistry: реєстр моделей, розподілів і методів чутливості (Registry + Strategy, SRS-FUN-09…11)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from mcunc.domain.distributions import BUILTIN_DISTRIBUTIONS, DistributionStrategy
from mcunc.domain.errors import PluginError, failed_precondition
from mcunc.domain.models import BUILTIN_MODELS, MODEL_PORT_METHODS, TrajectoryModel

DISTRIBUTION_PORT_METHODS = ("validate", "from_normal", "moments", "support")
SENSITIVITY_PORT_METHODS = ("analyze",)

PORT_METHODS: dict[str, tuple[str, ...]] = {
    "model": MODEL_PORT_METHODS,
    "distribution": DISTRIBUTION_PORT_METHODS,
    "sensitivity": SENSITIVITY_PORT_METHODS,
}
PORT_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "model": ("code", "version", "inputs"),
    "distribution": ("kind", "param_names"),
    "sensitivity": ("code",),
}


@dataclass(frozen=True)
class RegisteredModel:
    model: TrajectoryModel
    plugin_sha256: str | None
    plugin_name: str | None


def check_port(plugin_name: str, obj: Any) -> str:
    """Перевіряє, що об'єкт плагіна реалізує порт свого типу (SRS-FUN-13).

    Повідомлення про помилку містить ім'я плагіна і ім'я відсутнього методу.
    """
    kind = getattr(obj, "plugin_kind", None)
    if kind not in PORT_METHODS:
        raise PluginError(plugin_name, "PLUGIN_KIND_UNKNOWN",
                          f"attribute 'plugin_kind' must be one of {sorted(PORT_METHODS)}, got {kind!r}")
    for attr in PORT_ATTRIBUTES[kind]:
        if not hasattr(obj, attr):
            raise PluginError(plugin_name, "PLUGIN_INTERFACE_MISSING", f"missing attribute '{attr}'")
    for method in PORT_METHODS[kind]:
        if not callable(getattr(obj, method, None)):
            raise PluginError(plugin_name, "PLUGIN_INTERFACE_MISSING", f"missing method '{method}'")
    return str(kind)


class PluginRegistry:
    def __init__(self) -> None:
        self._models: dict[str, RegisteredModel] = {}
        self._distributions: dict[str, DistributionStrategy] = dict(BUILTIN_DISTRIBUTIONS)
        self._sensitivity: dict[str, Any] = {}

    @classmethod
    def with_builtins(cls) -> PluginRegistry:
        reg = cls()
        for model in BUILTIN_MODELS:
            reg.register_model(model)
        return reg

    def register_model(self, model: TrajectoryModel, plugin_sha256: str | None = None,
                       plugin_name: str | None = None) -> None:
        if model.code in self._models:
            raise PluginError(plugin_name or model.code, "PLUGIN_DUPLICATE_CODE",
                              f"model code '{model.code}' is already registered")
        self._models[model.code] = RegisteredModel(model, plugin_sha256, plugin_name)

    def register(self, obj: Any, plugin_sha256: str, plugin_name: str) -> None:
        kind = check_port(plugin_name, obj)
        if kind == "model":
            self.register_model(obj, plugin_sha256, plugin_name)
        elif kind == "distribution":
            if obj.kind in self._distributions:
                raise PluginError(plugin_name, "PLUGIN_DUPLICATE_CODE", f"distribution '{obj.kind}' exists")
            self._distributions[obj.kind] = obj
        else:
            self._sensitivity[obj.code] = obj

    def model(self, code: str) -> RegisteredModel:
        try:
            return self._models[code]
        except KeyError:
            raise failed_precondition("MODEL_NOT_REGISTERED", f"model '{code}' is not registered",
                                      model=code) from None

    def models(self) -> Iterable[RegisteredModel]:
        return tuple(self._models.values())

    @property
    def distributions(self) -> dict[str, DistributionStrategy]:
        return self._distributions

    @property
    def sensitivity_methods(self) -> dict[str, Any]:
        return self._sensitivity
