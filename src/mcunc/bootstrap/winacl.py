"""Перевірка DACL каталогу плагінів у Windows (2.4.2, п. 4; SRS-NFR-SEC-04).

Аналог POSIX-умови «не доступний на запис групі й іншим»: каталог плагінів і allow-list не повинні
надавати права запису широким групам — Everyone, Authenticated Users, BUILTIN\\Users, Guests,
INTERACTIVE. DACL читається через ``GetNamedSecurityInfoW``; NULL DACL означає повний доступ для всіх.
Елементи з прапорцем INHERIT_ONLY_ACE стосуються лише нащадків і не враховуються.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Any

BROAD_SIDS = {
    "S-1-1-0": "Everyone",
    "S-1-5-11": "Authenticated Users",
    "S-1-5-32-545": "BUILTIN\\Users",
    "S-1-5-32-546": "BUILTIN\\Guests",
    "S-1-5-4": "INTERACTIVE",
}
SE_FILE_OBJECT = 1
DACL_SECURITY_INFORMATION = 0x4
ACCESS_ALLOWED_ACE_TYPE = 0
INHERIT_ONLY_ACE = 0x08
# FILE_WRITE_DATA | FILE_APPEND_DATA | FILE_WRITE_EA | FILE_WRITE_ATTRIBUTES | DELETE | WRITE_DAC | WRITE_OWNER
# | GENERIC_ALL | GENERIC_WRITE
WRITE_MASK = 0x2 | 0x4 | 0x10 | 0x100 | 0x10000 | 0x40000 | 0x80000 | 0x10000000 | 0x40000000


class _AceHeader(ctypes.Structure):
    _fields_ = [("AceType", ctypes.c_ubyte), ("AceFlags", ctypes.c_ubyte), ("AceSize", wintypes.WORD)]


class _AccessAllowedAce(ctypes.Structure):
    _fields_ = [("Header", _AceHeader), ("Mask", wintypes.DWORD), ("SidStart", wintypes.DWORD)]


class _AclSizeInformation(ctypes.Structure):
    _fields_ = [("AceCount", wintypes.DWORD), ("AclBytesInUse", wintypes.DWORD), ("AclBytesFree", wintypes.DWORD)]


def broad_write_grants(path: str) -> list[str]:
    """Назви широких груп, яким DACL об'єкта ``path`` надає право запису; порожній список — безпечно."""
    if sys.platform != "win32":  # pragma: no cover - лише Windows
        return []
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    status = advapi.GetNamedSecurityInfoW(ctypes.c_wchar_p(path), SE_FILE_OBJECT, DACL_SECURITY_INFORMATION, None,
                                          None, ctypes.byref(dacl), None, ctypes.byref(descriptor))
    if status != 0:
        raise OSError(status, f"GetNamedSecurityInfoW failed for {path}")
    try:
        if not dacl.value:
            return ["NULL DACL (Everyone: full control)"]
        return _scan_dacl(advapi, kernel, dacl)
    finally:
        kernel.LocalFree(descriptor)


def _scan_dacl(advapi: Any, kernel: Any, dacl: ctypes.c_void_p) -> list[str]:
    info = _AclSizeInformation()
    if not advapi.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2):  # AclSizeInformation
        raise OSError(_last_error(), "GetAclInformation failed")
    found: list[str] = []
    for index in range(info.AceCount):
        ace_ptr = ctypes.c_void_p()
        if not advapi.GetAce(dacl, index, ctypes.byref(ace_ptr)):
            raise OSError(_last_error(), "GetAce failed")
        ace = ctypes.cast(ace_ptr, ctypes.POINTER(_AccessAllowedAce)).contents
        if ace.Header.AceType != ACCESS_ALLOWED_ACE_TYPE or ace.Header.AceFlags & INHERIT_ONLY_ACE:
            continue
        if not ace.Mask & WRITE_MASK:
            continue
        sid = _sid_string(advapi, kernel, int(ace_ptr.value or 0) + _AccessAllowedAce.SidStart.offset)
        if sid in BROAD_SIDS:
            found.append(BROAD_SIDS[sid])
    return found


def _last_error() -> int:
    getter = getattr(ctypes, "get_last_error", None)  # є лише у Windows
    return int(getter()) if getter is not None else 0


def _sid_string(advapi: Any, kernel: Any, sid_address: int) -> str:
    text = ctypes.c_wchar_p()
    if not advapi.ConvertSidToStringSidW(ctypes.c_void_p(sid_address), ctypes.byref(text)):
        raise OSError(_last_error(), "ConvertSidToStringSidW failed")
    try:
        return str(text.value)
    finally:
        kernel.LocalFree(text)
