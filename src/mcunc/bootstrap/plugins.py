"""PluginLoader: завантаження плагінів за allow-list SHA-256 (SRS-FUN-12, SRS-FUN-13, SRS-NFR-SEC-04).

Байти модуля читаються один раз, SHA-256 рахується саме від них, і модуль виконується з
тих самих байтів власним завантажувачем ``importlib`` — вікна TOCTOU між перевіркою та
імпортом немає (2.4.2, п. 4). Каталог плагінів і allow-list мають належати поточному
користувачу й не бути доступними на запис групі та іншим (POSIX).

Формат ``plugins.allow``: рядки ``<sha256> <ім'я_файлу>``; ``#`` — коментар.
Модуль плагіна оголошує ``MCUNC_PLUGINS`` — список об'єктів з атрибутом ``plugin_kind``.
"""

from __future__ import annotations

import hashlib
import importlib.abc
import importlib.util
import os
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path

from mcunc.bootstrap.winacl import broad_write_grants
from mcunc.domain.errors import PluginError
from mcunc.domain.registry import PluginRegistry

ALLOW_LIST_NAME = "plugins.allow"


@dataclass
class PluginLoadReport:
    loaded: list[tuple[str, str]] = field(default_factory=list)  # (ім'я файлу, sha256)
    rejected: list[PluginError] = field(default_factory=list)


class _BytesLoader(importlib.abc.SourceLoader):
    """Виконує модуль із перевірених байтів, без повторного читання файлу."""

    def __init__(self, data: bytes, path: str) -> None:
        self._data = data
        self._path = path

    def get_data(self, path: str) -> bytes:
        return self._data

    def get_filename(self, fullname: str) -> str:
        return self._path


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _check_not_writable_by_others(path: Path) -> None:
    if os.name != "posix":
        grants = broad_write_grants(str(path))
        if grants:
            raise PluginError(path.name, "PLUGIN_DIR_INSECURE",
                              f"'{path}' must not be writable by {', '.join(sorted(set(grants)))} (DACL)")
        return
    st = path.stat()
    if st.st_uid != os.getuid() or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise PluginError(path.name, "PLUGIN_DIR_INSECURE",
                          f"'{path}' must be owned by the current user and not writable by group/others")


def read_allow_list(path: Path) -> dict[str, str]:
    allow: dict[str, str] = {}
    if not path.exists():
        return allow
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(maxsplit=1)
        if len(parts) == 2 and len(parts[0]) == 64 and all(c in "0123456789abcdef" for c in parts[0]):
            allow[parts[0]] = parts[1].strip()
    return allow


def _exec_module(name: str, data: bytes, path: Path) -> object:
    module_name = f"mcunc_plugins.{name}"
    loader = _BytesLoader(data, str(path))
    spec = importlib.util.spec_from_loader(module_name, loader, origin=str(path))
    if spec is None:
        raise PluginError(name, "PLUGIN_IMPORT_FAILED", "cannot create module spec")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        loader.exec_module(module)
    except Exception as exc:
        sys.modules.pop(module_name, None)
        raise PluginError(name, "PLUGIN_IMPORT_FAILED", f"{type(exc).__name__}: {exc}") from exc
    return module


def load_plugins(plugin_dir: Path | None, registry: PluginRegistry) -> PluginLoadReport:
    """Завантажує дозволені плагіни з каталогу; відхилені плагіни повертаються у звіті."""
    report = PluginLoadReport()
    if plugin_dir is None or not plugin_dir.is_dir():
        return report
    allow_path = plugin_dir / ALLOW_LIST_NAME
    try:
        _check_not_writable_by_others(plugin_dir)
        if allow_path.exists():
            _check_not_writable_by_others(allow_path)
    except PluginError as exc:
        report.rejected.append(exc)
        return report
    allow = read_allow_list(allow_path)
    for path in sorted(plugin_dir.glob("*.py")):
        try:
            report.loaded.append(_load_one(path, allow, registry))
        except PluginError as exc:
            report.rejected.append(exc if exc.plugin == path.name else PluginError(path.name, exc.reason, exc.detail))
    return report


def _load_one(path: Path, allow: dict[str, str], registry: PluginRegistry) -> tuple[str, str]:
    """Один файл плагіна: SHA-256 з allow-list, виконання тих самих байтів, реєстрація MCUNC_PLUGINS."""
    data = path.read_bytes()
    digest = sha256_hex(data)
    if digest not in allow:
        raise PluginError(path.name, "PLUGIN_NOT_ALLOWED", f"sha256 {digest} is not in {ALLOW_LIST_NAME}")
    module = _exec_module(path.stem, data, path)
    objects = getattr(module, "MCUNC_PLUGINS", None)
    if not isinstance(objects, list | tuple) or not objects:
        raise PluginError(path.name, "PLUGIN_INTERFACE_MISSING", "missing attribute 'MCUNC_PLUGINS' (non-empty list)")
    for obj in objects:
        registry.register(obj, digest, path.name)
    return path.name, digest


def trust_plugin(plugin_file: Path) -> tuple[str, Path]:
    """Додає SHA-256 файлу до allow-list каталогу плагіна (команда ``mcunc plugin trust``)."""
    data = plugin_file.read_bytes()
    digest = sha256_hex(data)
    allow_path = plugin_file.parent / ALLOW_LIST_NAME
    existing = read_allow_list(allow_path)
    if digest not in existing:
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        fd = os.open(allow_path, flags, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(f"{digest} {plugin_file.name}\n")
    return digest, allow_path
