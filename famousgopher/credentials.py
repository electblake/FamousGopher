"""TMDB credentials stored outside the application settings."""
import ctypes
from contextlib import ExitStack
from ctypes import wintypes


TARGET = "FamousGopher/TMDB"
GENERIC = 1
LOCAL_MACHINE = 2
NOT_FOUND = 1168


class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
    ]


class WindowsCredentials:
    def __init__(self, target=TARGET):
        self.target = target
        api = ctypes.WinDLL("Advapi32", use_last_error=True)
        self.read_credential = api.CredReadW
        self.read_credential.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                         ctypes.POINTER(ctypes.POINTER(Credential))]
        self.read_credential.restype = wintypes.BOOL
        self.write_credential = api.CredWriteW
        self.write_credential.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
        self.write_credential.restype = wintypes.BOOL
        self.delete_credential = api.CredDeleteW
        self.delete_credential.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        self.delete_credential.restype = wintypes.BOOL
        self.free_credential = api.CredFree
        self.free_credential.argtypes = [ctypes.c_void_p]
        self.free_credential.restype = None

    def read(self):
        pointer = ctypes.POINTER(Credential)()
        if not self.read_credential(self.target, GENERIC, 0, ctypes.byref(pointer)):
            error = ctypes.get_last_error()
            if error == NOT_FOUND:
                return None
            raise ctypes.WinError(error)
        with ExitStack() as cleanup:
            cleanup.callback(self.free_credential, pointer)
            entry = pointer.contents
            return ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize).decode("utf-16-le")

    def save(self, token):
        encoded = token.encode("utf-16-le")
        blob = (ctypes.c_ubyte * len(encoded)).from_buffer_copy(encoded)
        entry = Credential(Type=GENERIC, TargetName=self.target, CredentialBlobSize=len(encoded),
                           CredentialBlob=blob, Persist=LOCAL_MACHINE)
        if not self.write_credential(ctypes.byref(entry), 0):
            raise ctypes.WinError(ctypes.get_last_error())

    def remove(self):
        if not self.delete_credential(self.target, GENERIC, 0):
            raise ctypes.WinError(ctypes.get_last_error())


class SessionCredentials:
    def __init__(self):
        self.token = None

    def read(self):
        return self.token

    def save(self, token):
        self.token = token

    def remove(self):
        self.token = None
