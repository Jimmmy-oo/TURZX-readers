"""Model-verified Windows EC temperature and optional Core Temp snapshots."""
import ctypes as C
from ctypes import wintypes as W
import math
from functools import lru_cache
import time
import winreg


class SharedData(C.Structure):
    _pack_ = 4
    _fields_ = [
        ("load", C.c_uint32 * 256), ("tjmax", C.c_uint32 * 128),
        ("cores", C.c_uint32), ("sockets", C.c_uint32),
        ("temp", C.c_float * 256), ("vid", C.c_float), ("speed", C.c_float),
        ("fsb", C.c_float), ("multiplier", C.c_float), ("name", C.c_char * 100),
        ("fahrenheit", C.c_ubyte), ("delta", C.c_ubyte),
        ("tdp_supported", C.c_ubyte), ("power_supported", C.c_ubyte),
        ("version", C.c_uint32), ("tdp", C.c_uint32 * 128),
        ("power", C.c_float * 128), ("multipliers", C.c_float * 256),
    ]


def decode(data):
    # This reader targets the first processor, just like its CPU model label.
    if not (1 <= data.cores <= 256 and 1 <= data.sockets <= 128 and
            data.cores*data.sockets <= 256 and data.name and
            data.fahrenheit <= 1 and data.delta <= 1):
        return (), None
    values = []
    for value in data.temp[:data.cores]:
        if data.fahrenheit:
            value = (value-(0 if data.delta else 32))*5/9
        if data.delta:
            if not 50 <= data.tjmax[0] <= 130:
                return (), None
            value = data.tjmax[0] - value
        values.append(round(value,1) if math.isfinite(value) and 0 < value <= 130 else None)
    watts = data.power[0]
    power = round(watts,1) if (data.version>=2 and data.power_supported==1 and 0<watts<=2000) else None
    return tuple(values),power


kernel = C.WinDLL("kernel32",use_last_error=True)
open_map = kernel.OpenFileMappingW
open_map.argtypes = (W.DWORD,W.BOOL,W.LPCWSTR)
open_map.restype = W.HANDLE
view_map = kernel.MapViewOfFile
view_map.argtypes = (W.HANDLE,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
view_map.restype = C.c_void_p
kernel.UnmapViewOfFile.argtypes = (C.c_void_p,)
kernel.CloseHandle.argtypes = (W.HANDLE,)


def sample():
    # Do not pin a dead writer's mapping or create one when the tool is absent.
    for name in ("CoreTempMappingObjectEx", "Global\\CoreTempMappingObjectEx"):
        handle = open_map(4,False,name)
        if not handle:
            continue
        try:
            address = view_map(handle,4,0,0,C.sizeof(SharedData))
            if address:
                try:
                    return decode(SharedData.from_buffer_copy(C.string_at(address,C.sizeof(SharedData))))
                finally:
                    kernel.UnmapViewOfFile(address)
        finally:
            kernel.CloseHandle(handle)
    return (),None


@lru_cache(maxsize=1)
def honor_cpu_zone():
    # A thermal zone on another computer could be the case, battery or board.
    # Only accept the inspected GLO-FX6 _TZ.TZ01._TMP implementation which
    # reads EC0.CTMP. Check firmware again after BIOS updates.
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\BIOS") as bios:
            model = tuple(winreg.QueryValueEx(bios,k)[0] for k in ("SystemManufacturer","SystemProductName"))
        if model != ("HONOR","GLO-FX6"):
            return False
        read = kernel.GetSystemFirmwareTable
        read.argtypes = (W.DWORD,W.DWORD,C.c_void_p,W.DWORD)
        read.restype = W.DWORD
        provider,table = int.from_bytes(b"ACPI","big"),int.from_bytes(b"DSDT","little")
        size = read(provider,table,None,0)
        if not 36 <= size <= 4*1024*1024:
            return False
        buf = C.create_string_buffer(size)
        if read(provider,table,buf,size)!=size:
            return False
        data = buf.raw
        index = data.find(b"TZ01\x08PTMP")
        return (data[:4]==b"DSDT" and data[10:24]==b"HONOR\0ADL-P-M\0" and index>=0
                and b"_TMP\x08\xa0\n\x92ETMD\xa4\x0b\xcc\x0b\xa0D\x06ECOKp\\/\x05_SB_PC00LPCBEC0_CTMP"
                in data[index:index+240])
    except (OSError,AttributeError):
        return False


def ec_celsius(raw):
    # AML returns CTMP * 10 + 2732. Exclude firmware fallbacks 3020/3030.
    if 2732 < raw <= 4032 and raw%10==2:
        return (raw-2732)//10
    return None


class CounterValue(C.Structure):
    _fields_ = [("status",W.DWORD),("value",C.c_int64)]


class CpuZone:
    def __init__(self):
        self.query = W.HANDLE()
        self.counter = W.HANDLE()
        self.retry = 0
        self.enabled = honor_cpu_zone()

    def sample(self):
        if not self.enabled or time.monotonic()<self.retry:
            return None
        try:
            if not self.query:
                self.pdh = C.WinDLL("pdh")
                path = r"\Thermal Zone Information(\_TZ.TZ01)\High Precision Temperature"
                if (self.pdh.PdhOpenQueryW(None,0,C.byref(self.query)) or
                    self.pdh.PdhAddEnglishCounterW(self.query,path,0,C.byref(self.counter))):
                    self.close()
                    return None
            result = CounterValue()
            # PDH_FMT_LARGE | PDH_FMT_NOCAP100 | PDH_FMT_NOSCALE
            if (not self.pdh.PdhCollectQueryData(self.query)
                and not self.pdh.PdhGetFormattedCounterValue(self.counter,0x9400,None,C.byref(result))
                and result.status in (0,1)):
                return ec_celsius(result.value)
        except (AttributeError,OSError):
            pass
        self.close()
        return None

    def close(self):
        if self.query:
            self.pdh.PdhCloseQuery(self.query)
            self.query = W.HANDLE()
        self.retry = time.monotonic()+15
