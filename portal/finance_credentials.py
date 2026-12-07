"""Use the current Windows user's Credential Manager for Binance credentials."""

import ctypes
import json
from ctypes import wintypes


TARGET = "PersonalOS/finance/local/binance"
GENERIC = 1
PERSIST_LOCAL_MACHINE = 2
NOT_FOUND = 1168


class Credential(ctypes.Structure):
    _fields_ = [
        ("flags", wintypes.DWORD), ("type", wintypes.DWORD), ("target", wintypes.LPWSTR),
        ("comment", wintypes.LPWSTR), ("written", wintypes.FILETIME), ("size", wintypes.DWORD),
        ("blob", ctypes.POINTER(ctypes.c_ubyte)), ("persist", wintypes.DWORD),
        ("attributes_count", wintypes.DWORD), ("attributes", ctypes.c_void_p),
        ("alias", wintypes.LPWSTR), ("username", wintypes.LPWSTR),
    ]


def windows_api():
    if not hasattr(ctypes, "WinDLL"):
        raise OSError("Windows 凭据管理器不可用")
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    pointer = ctypes.POINTER(Credential)
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(pointer)]
    api.CredReadW.restype = wintypes.BOOL
    api.CredWriteW.argtypes = [pointer, wintypes.DWORD]
    api.CredWriteW.restype = wintypes.BOOL
    api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    api.CredDeleteW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    return api


def read():
    api = windows_api()
    result = ctypes.POINTER(Credential)()
    if not api.CredReadW(TARGET, GENERIC, 0, ctypes.byref(result)):
        if ctypes.get_last_error() == NOT_FOUND:
            return None
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        value = result.contents
        key, secret = json.loads(ctypes.string_at(value.blob, value.size))
        if not all(isinstance(item, str) and item for item in (key, secret)):
            raise ValueError("币安凭据无效")
        return key, secret
    finally:
        api.CredFree(result)


def save(key, secret):
    api = windows_api()
    payload = json.dumps((key, secret)).encode("utf-8")
    buffer = (ctypes.c_ubyte * len(payload)).from_buffer_copy(payload)
    value = Credential(type=GENERIC, target=TARGET, size=len(payload), blob=buffer,
                       persist=PERSIST_LOCAL_MACHINE, username="PersonalOS")
    try:
        if not api.CredWriteW(ctypes.byref(value), 0):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        ctypes.memset(buffer, 0, len(buffer))


def remove():
    api = windows_api()
    if not api.CredDeleteW(TARGET, GENERIC, 0) and ctypes.get_last_error() != NOT_FOUND:
        raise ctypes.WinError(ctypes.get_last_error())
