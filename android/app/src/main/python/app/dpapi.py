"""Windows DPAPI helpers for the local API key.

The key is protected with CryptProtectData under the current Windows user.
This is not a master-password scheme: another process running as the same
Windows user can still ask DPAPI to decrypt it. It protects at-rest copies
from casual reads and from other Windows users/machines.
"""
from __future__ import annotations

import base64
import ctypes
import os
from ctypes import wintypes


class DPAPIError(RuntimeError):
    pass


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


_ENTROPY = b"youpu-settings-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_crypt32 = None
_kernel32 = None


def _load_libraries():
    global _crypt32, _kernel32
    if os.name != "nt":
        raise DPAPIError("DPAPI is only available on Windows")
    if _crypt32 is None:
        _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        _crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),
            wintypes.LPCWSTR,
            ctypes.POINTER(_DATA_BLOB),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DATA_BLOB),
        ]
        _crypt32.CryptProtectData.restype = wintypes.BOOL
        _crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),
            ctypes.POINTER(wintypes.LPWSTR),
            ctypes.POINTER(_DATA_BLOB),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DATA_BLOB),
        ]
        _crypt32.CryptUnprotectData.restype = wintypes.BOOL
        _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        _kernel32.LocalFree.restype = ctypes.c_void_p
    return _crypt32, _kernel32


def _blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _free(ptr) -> None:
    _crypt32, kernel32 = _load_libraries()  # noqa: F841
    if ptr:
        kernel32.LocalFree(ctypes.cast(ptr, ctypes.c_void_p))


def _protect_raw(data: bytes) -> bytes:
    if os.name != "nt":
        return data
    crypt32, _ = _load_libraries()
    in_blob, _in_buf = _blob(data)
    entropy_blob, _entropy_buf = _blob(_ENTROPY)
    out = _DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out),
    )
    if not ok:
        raise DPAPIError(f"CryptProtectData failed: {ctypes.FormatError(ctypes.get_last_error()).strip()}")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _free(out.pbData)


def _unprotect_raw(data: bytes) -> bytes:
    if os.name != "nt":
        return data
    crypt32, _ = _load_libraries()
    in_blob, _in_buf = _blob(data)
    entropy_blob, _entropy_buf = _blob(_ENTROPY)
    out = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out),
    )
    if not ok:
        raise DPAPIError(f"CryptUnprotectData failed: {ctypes.FormatError(ctypes.get_last_error()).strip()}")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _free(out.pbData)


def protect_text(text: str) -> str:
    if not isinstance(text, str) or not text:
        raise DPAPIError("empty text")
    return base64.b64encode(_protect_raw(text.encode("utf-8"))).decode("ascii")


def unprotect_text(token: str) -> str:
    if not isinstance(token, str) or not token:
        raise DPAPIError("empty token")
    try:
        raw = base64.b64decode(token.encode("ascii"), validate=True)
    except Exception as exc:  # noqa: BLE001
        raise DPAPIError("invalid base64 token") from exc
    return _unprotect_raw(raw).decode("utf-8")
