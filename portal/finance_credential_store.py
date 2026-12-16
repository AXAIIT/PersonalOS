"""One generic Windows credential for the current user, independent of release/profile.

Only runlocal calls this module. Never export either value to a child process.
"""
import ctypes as ct
import os


TARGET = "PersonalOS:Alpaca"
_GENERIC = 1
_LOCAL_MACHINE = 2  # Persist for this user on this computer, not enterprise roaming.
_NOT_FOUND = 1168
_MAX_BLOB = 5 * 512


class _Credential(ct.Structure):
    # wincred.h CREDENTIALW: LastWritten is a FILETIME (two DWORDs).
    _fields_ = [
        ("Flags", ct.c_uint32), ("Type", ct.c_uint32),
        ("TargetName", ct.c_wchar_p), ("Comment", ct.c_wchar_p),
        ("LastWritten", ct.c_uint32 * 2), ("CredentialBlobSize", ct.c_uint32),
        ("CredentialBlob", ct.c_void_p), ("Persist", ct.c_uint32),
        ("AttributeCount", ct.c_uint32), ("Attributes", ct.c_void_p),
        ("TargetAlias", ct.c_wchar_p), ("UserName", ct.c_wchar_p),
    ]


def enabled():
    return os.name == "nt" and os.getenv("PERSONALOS_NO_KEYRING") != "1"


def _api():
    if not enabled():
        raise OSError("Windows credential store disabled")
    dll = ct.WinDLL("advapi32.dll", use_last_error=True, winmode=0x800)  # SYSTEM32 only.
    entry = ct.POINTER(_Credential)
    dll.CredWriteW.argtypes = [entry, ct.c_uint32]
    dll.CredWriteW.restype = ct.c_int
    dll.CredReadW.argtypes = [ct.c_wchar_p, ct.c_uint32, ct.c_uint32, ct.POINTER(entry)]
    dll.CredReadW.restype = ct.c_int
    dll.CredFree.argtypes = [ct.c_void_p]
    dll.CredFree.restype = None
    return dll


def valid(pair):
    return len(pair) == 2 and all(
        value and value.isascii() and value.isprintable() and " " not in value for value in pair
    )


def save(pair):
    if not valid(pair):
        raise ValueError("Invalid Alpaca credential")
    payload = "\n".join(pair).encode("ascii")
    if len(payload) > _MAX_BLOB:
        raise ValueError("Alpaca credential too long")
    api = _api()
    buffer = ct.create_string_buffer(payload)
    try:
        # Save ID and secret atomically. Neither belongs in visible credential metadata.
        entry = _Credential(Type=_GENERIC, TargetName=TARGET, UserName="PersonalOS",
                            CredentialBlobSize=len(payload), CredentialBlob=ct.addressof(buffer),
                            Persist=_LOCAL_MACHINE)
        if not api.CredWriteW(ct.byref(entry), 0):
            raise OSError("Alpaca credential write failed")
    finally:
        ct.memset(buffer, 0, ct.sizeof(buffer))


def load():
    api = _api()
    result = ct.POINTER(_Credential)()
    if not api.CredReadW(TARGET, _GENERIC, 0, ct.byref(result)):
        if ct.get_last_error() == _NOT_FOUND:
            return None
        raise OSError("Alpaca credential read failed")
    try:
        entry = result.contents
        if (entry.Type != _GENERIC or entry.Persist != _LOCAL_MACHINE or not entry.CredentialBlob
                or not 0 < entry.CredentialBlobSize <= _MAX_BLOB):
            raise ValueError("Unexpected Alpaca credential format")
        raw = ct.string_at(entry.CredentialBlob, entry.CredentialBlobSize)
        pair = tuple(raw.decode("ascii").split("\n"))
        if not valid(pair):
            raise ValueError("Invalid saved Alpaca credential")
        return pair
    finally:
        api.CredFree(result)
