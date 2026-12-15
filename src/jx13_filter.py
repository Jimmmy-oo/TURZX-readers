"""Reader side of the local, optional JX-13 KMDF filter. Never installs drivers."""
import ctypes as C
from ctypes import wintypes as W
from time import monotonic

from hotkeys import PREVIOUS, NEXT

_kernel = C.WinDLL("kernel32", use_last_error=True)
_open = _kernel.CreateFileW
_open.argtypes = (W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, W.HANDLE)
_open.restype = W.HANDLE
_io = _kernel.DeviceIoControl
_io.argtypes = (W.HANDLE, W.DWORD, C.c_void_p, W.DWORD, C.c_void_p, W.DWORD,
                C.POINTER(W.DWORD), C.c_void_p)
_io.restype = W.BOOL
_close = _kernel.CloseHandle
_close.argtypes = (W.HANDLE,)
_close.restype = W.BOOL
_fetch = (0x22 << 16) | (3 << 14) | (0x913 << 2)


class LocalFilter:
    def __init__(self):
        self.handle = None
        self.reading = False
        self.retry = 0
        self.buffer = (C.c_ubyte * 32)()

    def set_reading(self, enabled):
        self.reading = bool(enabled)
        if not self.reading:
            self.release()
            self.retry = 0

    def release(self):
        if self.handle:
            _close(self.handle)
            self.handle = None

    def poll(self):
        if not self.reading:
            return ()
        if not self.handle:
            now = monotonic()
            if now < self.retry:
                return ()
            self.retry = now + 5
            handle = _open(r"\\.\Jx13LocalReader", 0xC0000000, 0, None, 3, 0, None)
            if not handle or handle == W.HANDLE(-1).value:
                return ()
            self.handle = handle
        n = W.DWORD()
        if not _io(self.handle, _fetch, None, 0, self.buffer, len(self.buffer), C.byref(n), None):
            self.release()
            self.retry = monotonic() + 5
            return ()
        return tuple(a for a in self.buffer[:n.value] if a in (PREVIOUS, NEXT))
