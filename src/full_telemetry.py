"""Read the extra full-screen gauges without launching background tools."""
import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
import os
import shutil
import time
from uuid import UUID

class ProcessorPower(C.Structure):
    _fields_ = [(name, W.ULONG) for name in
                ("number", "maximum", "current", "limit", "idle_max", "idle_current")]

class InterfaceRow(C.Structure):
    _fields_ = [("name", W.WCHAR * 256)] + [(field, W.DWORD) for field in
        ("index", "type", "mtu", "speed", "address_length")] + [("address", W.BYTE * 8)] + [
        (field, W.DWORD) for field in
        ("admin", "oper", "changed", "received", "in_unicast", "in_other", "in_discards",
         "in_errors", "in_unknown", "sent", "out_unicast", "out_other", "out_discards",
         "out_errors", "out_queue", "description_length")] + [("description", W.BYTE * 256)]

def bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn

def guid(value):
    return C.create_string_buffer(UUID(value).bytes_le, 16)

def method(pointer, slot, *args, result=C.c_long):
    table = C.cast(pointer, C.POINTER(C.POINTER(C.c_void_p))).contents
    return C.WINFUNCTYPE(result, C.c_void_p, *args)(table[slot])

def audio_volume():
    ole = C.WinDLL("ole32")
    initialized = ole.CoInitializeEx(None, 2)
    if initialized < 0 and initialized != -2147417850:
        return None
    enumerator, endpoint, volume = C.c_void_p(), C.c_void_p(), C.c_void_p()
    ptr, out = C.c_void_p, C.POINTER(C.c_void_p)
    try:
        create = bind(ole, "CoCreateInstance", C.c_long, ptr, ptr, W.DWORD, ptr, out)
        if create(guid("BCDE0395-E52F-467C-8E3D-C4579291692E"), None, 1,
                  guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), C.byref(enumerator)) < 0:
            return None
        if method(enumerator, 4, C.c_int, C.c_int, out)(enumerator, 0, 1, C.byref(endpoint)) < 0:
            return None
        if method(endpoint, 3, ptr, W.DWORD, ptr, out)(
                endpoint, guid("5CDF2C82-841E-4546-9722-0CF74078229A"), 23, None, C.byref(volume)) < 0:
            return None
        value = C.c_float()
        if method(volume, 9, C.POINTER(C.c_float))(volume, C.byref(value)) == 0:
            return round(100 * value.value)
        return None
    finally:
        for item in (volume, endpoint, enumerator):
            if item:
                method(item, 2, result=W.ULONG)(item)
        if initialized >= 0:
            ole.CoUninitialize()

@dataclass(frozen=True, slots=True)
class ExtraReadings:
    cpu_mhz: int | None = None
    volume: int | None = None
    upload: int | None = None
    download: int | None = None
    disk_c: int | None = None
    disk_d: int | None = None
    clock: str = "—"

def disk_percent(root):
    try:
        disk = shutil.disk_usage(root)
        return round(100 * disk.used / disk.total) if disk.total else None
    except OSError:
        return None

class FullMonitor:
    def __init__(self):
        ip = C.WinDLL("iphlpapi")
        self.best_interface = bind(ip, "GetBestInterface", W.DWORD, W.DWORD, C.POINTER(W.DWORD))
        self.interface = bind(ip, "GetIfEntry", W.DWORD, C.POINTER(InterfaceRow))
        self.power = bind(C.WinDLL("powrprof"), "CallNtPowerInformation", C.c_long,
                          C.c_int, C.c_void_p, W.ULONG, C.c_void_p, W.ULONG)
        self.processors = (ProcessorPower * (os.cpu_count() or 1))()
        self.previous = None
        self.volume_due = self.disk_due = 0.0
        self.volume = None
        self.disk = (None, None)

    def rates(self):
        index = W.DWORD()
        if self.best_interface(0x01010101, C.byref(index)):
            self.previous = None
            return None, None
        row = InterfaceRow(index=index.value)
        if self.interface(C.byref(row)):
            self.previous = None
            return None, None
        now = time.monotonic()
        previous, self.previous = self.previous, (index.value, now, row.sent, row.received)
        if previous is None or previous[0] != index.value or not 0.05 <= now - previous[1] <= 10:
            return None, None
        elapsed = now - previous[1]
        return (round(((row.sent - previous[2]) & 0xffffffff) / elapsed),
                round(((row.received - previous[3]) & 0xffffffff) / elapsed))

    def sample(self):
        frequency = None
        if self.power(11, None, 0, self.processors, C.sizeof(self.processors)) == 0:
            speeds = [core.current for core in self.processors if core.current]
            if speeds:
                frequency = max(speeds)
        upload, download = self.rates()
        now = time.monotonic()
        if now >= self.volume_due:
            self.volume = audio_volume()
            self.volume_due = now + 3
        if now >= self.disk_due:
            self.disk = disk_percent("C:\\"), disk_percent("D:\\")
            self.disk_due = now + 20
        return ExtraReadings(frequency, self.volume, upload, download, *self.disk,
                             time.strftime("%H:%M:%S"))
