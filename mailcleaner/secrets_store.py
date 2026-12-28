"""Keep app passwords in Windows Credential Manager, encrypted for this Windows user."""
import ctypes
from ctypes import wintypes

GENERIC, THIS_PC, NOT_FOUND = 1, 2, 1168


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.c_void_p),
        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR)]


def _api():
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(_Credential))]
    api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    api.CredFree.argtypes = [ctypes.c_void_p]
    return api


def _name(address: str) -> str:
    return f"MailCleaner:{address}"


def save(address: str, password: str) -> None:
    data = password.encode("utf-8")
    blob = ctypes.create_string_buffer(data, len(data))
    item = _Credential(Type=GENERIC, TargetName=_name(address), CredentialBlobSize=len(data),
                       CredentialBlob=ctypes.cast(blob, ctypes.c_void_p), Persist=THIS_PC,
                       UserName=address)
    if not _api().CredWriteW(ctypes.byref(item), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def read(address: str) -> str | None:
    api, found = _api(), ctypes.POINTER(_Credential)()
    if not api.CredReadW(_name(address), GENERIC, 0, ctypes.byref(found)):
        if ctypes.get_last_error() == NOT_FOUND:
            return None
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        item = found.contents
        return ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("utf-8")
    finally:
        api.CredFree(found)


def delete(address: str) -> None:
    if not _api().CredDeleteW(_name(address), GENERIC, 0):
        if ctypes.get_last_error() != NOT_FOUND:
            raise ctypes.WinError(ctypes.get_last_error())
