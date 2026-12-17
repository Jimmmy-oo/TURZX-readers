"""Read RAM and NVIDIA metrics through existing Windows and driver interfaces."""

import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path
from time import monotonic

from full_telemetry import ExtraReadings, FullMonitor

GiB = 2**30
SYSTEM32 = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32"

class MemoryStatus(C.Structure):
    _fields_ = [("length", W.DWORD), ("load", W.DWORD)] + [
        (name, C.c_uint64) for name in ("total_physical", "available_physical", "total_page",
                                       "available_page", "total_virtual", "available_virtual",
                                       "extended_virtual")]

class GpuUtilization(C.Structure):
    _fields_ = [("gpu", C.c_uint), ("memory", C.c_uint)]

class GpuMemory(C.Structure):
    _fields_ = [(name, C.c_uint64) for name in ("total", "free", "used")]

@dataclass(frozen=True, slots=True)
class Readings:
    cpu: int | None = None
    ram: int | None = None
    ram_used: float | None = None
    ram_total: float | None = None
    gpu: int | None = None
    gpu_temp: int | None = None
    vram_used: float | None = None
    vram_total: float | None = None
    gpu_name: str | None = None
    gpu_mhz: int | None = None
    gpu_watts: float | None = None
    extra: ExtraReadings | None = None
    core_temps: tuple = ()
    cpu_watts: float | None = None
    ec_cpu: int | None = None

    @property
    def cpu_temp(self):
        if self.ec_cpu is not None:
            return self.ec_cpu
        return self.core_max

    @property
    def core_max(self):
        return max((t for t in self.core_temps if t is not None), default=None)

def function(library, name, *arguments):
    target = getattr(library, name)
    target.argtypes = arguments
    target.restype = C.c_int
    return target

@lru_cache(maxsize=1)
def _nvml():
    return C.CDLL(str(SYSTEM32 / "nvml.dll"))


class Sensors:
    period = 1
    zone = None
    def __init__(self, cpu):
        self.cpu = cpu
        self.full_monitor = None
        self.due = self.slow_gpu_due = 0.0
        self.last_full = False
        self.readings = Readings()
        self.gpu_details = (None, None, None)
        self.clock = self.watts = None
        self.memory = function(C.windll.kernel32, "GlobalMemoryStatusEx", C.POINTER(MemoryStatus))
        self.gpu = None
        self.gpu_name = None
        self.shutdown = None
        try:
            nvml = _nvml()
            start = function(nvml, "nvmlInit_v2")
            stop = function(nvml, "nvmlShutdown")
            handle = C.c_void_p()
            find = function(nvml, "nvmlDeviceGetHandleByIndex_v2", C.c_uint, C.POINTER(C.c_void_p))
            self.util = function(nvml, "nvmlDeviceGetUtilizationRates", C.c_void_p, C.POINTER(GpuUtilization))
            self.temp = function(nvml, "nvmlDeviceGetTemperature", C.c_void_p, C.c_uint, C.POINTER(C.c_uint))
            self.vram = function(nvml, "nvmlDeviceGetMemoryInfo", C.c_void_p, C.POINTER(GpuMemory))
            if hasattr(nvml, "nvmlDeviceGetClockInfo"):
                self.clock = function(nvml, "nvmlDeviceGetClockInfo", C.c_void_p, C.c_uint, C.POINTER(C.c_uint))
            if hasattr(nvml, "nvmlDeviceGetPowerUsage"):
                self.watts = function(nvml, "nvmlDeviceGetPowerUsage", C.c_void_p, C.POINTER(C.c_uint))
            if start() == 0:
                self.shutdown = stop
                if find(0, C.byref(handle)) == 0:
                    self.gpu = handle
                    name = function(nvml, "nvmlDeviceGetName", C.c_void_p, C.c_char_p, C.c_uint)
                    buffer = C.create_string_buffer(96)
                    if name(handle, buffer, len(buffer)) == 0:
                        self.gpu_name = buffer.value.decode("ascii", errors="replace")
        except (OSError, AttributeError):
            pass

    def sample(self, *, full=False):
        now = monotonic()
        if now < self.due and full == self.last_full:
            return self.readings
        self.due, self.last_full = now + (self.period if full else 1), full
        cpu = self.cpu.sample()
        memory = MemoryStatus(length=C.sizeof(MemoryStatus))
        ram = used = total = None
        if self.memory(C.byref(memory)):
            ram = int(memory.load)
            used = round((memory.total_physical - memory.available_physical) / GiB, 1)
            total = round(memory.total_physical / GiB, 1)
        gpu = degrees = vram_used = vram_total = mhz = watts = extra = None
        if self.gpu is not None:
            load = GpuUtilization()
            if self.util(self.gpu, C.byref(load)) == 0 and load.gpu <= 100:
                gpu = int(load.gpu)
            if full or now >= self.slow_gpu_due:
                temp, vram = C.c_uint(), GpuMemory()
                if self.temp(self.gpu, 0, C.byref(temp)) == 0 and temp.value <= 130:
                    degrees = int(temp.value)
                if self.vram(self.gpu, C.byref(vram)) == 0 and vram.used <= vram.total:
                    vram_used, vram_total = round(vram.used / GiB, 1), round(vram.total / GiB, 1)
                self.gpu_details = degrees, vram_used, vram_total
                self.slow_gpu_due = now + 2
            degrees, vram_used, vram_total = self.gpu_details
            if full:
                clock, power = C.c_uint(), C.c_uint()
                if self.clock and self.clock(self.gpu, 0, C.byref(clock)) == 0:
                    mhz = clock.value
                if self.watts and self.watts(self.gpu, C.byref(power)) == 0:
                    watts = round(power.value / 1000, 1)
        temps, cpu_watts, ec = (), None, None
        if full:
            import cpu_temperature
            if self.zone is None:
                self.zone = cpu_temperature.CpuZone()
            ec = self.zone.sample()
            temps, cpu_watts = cpu_temperature.sample()
            if self.full_monitor is None:
                self.full_monitor = FullMonitor()
            extra = self.full_monitor.sample()
        self.readings = Readings(cpu, ram, used, total, gpu, degrees, vram_used, vram_total,
                                 self.gpu_name, mhz, watts, extra, temps, cpu_watts, ec)
        return self.readings

    def close(self):
        if self.zone:
            self.zone.close()
            self.zone = None
        if self.shutdown:
            self.shutdown()
            self.shutdown = None
            self.gpu = None
