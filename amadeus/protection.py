"""Windows current-user DPAPI. Never prompt, never fall back to plaintext."""
import ctypes
import os


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def transform(data, *, decrypt=False):
    if os.name != "nt":
        raise OSError("需要 Windows DPAPI")
    raw = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(raw))
    result = Blob()
    api = ctypes.WinDLL("crypt32", use_last_error=True)
    op = api.CryptUnprotectData if decrypt else api.CryptProtectData
    op.argtypes = (ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(Blob))
    op.restype = ctypes.c_int
    if not op(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = (ctypes.c_void_p,)
        free.restype = ctypes.c_void_p
        free(result.data)
