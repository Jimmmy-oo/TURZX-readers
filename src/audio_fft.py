"""WASAPI shared render loopback. Used on the display worker only."""
import ctypes as C
from ctypes import byref, c_void_p as Ptr, c_uint32 as U32
from collections import deque
from functools import lru_cache
import math
import time

from full_telemetry import method, guid, bind

N = 2048
BANDS = 48
OUT = C.POINTER(Ptr)


@lru_cache(maxsize=1)
def plan(rate):
    window = [.5 - .5*math.cos(2*math.pi*i/N) for i in range(N)]
    # Interleave the even and odd real samples as a half-size complex transform.
    order = [2*int(f"{i:010b}"[::-1], 2) for i in range(N//2)]
    stages = []
    size = 1
    while size < N//2:
        stages.append([complex(math.cos(-math.pi*k/size), math.sin(-math.pi*k/size))
                       for k in range(size)])
        size *= 2
    edges = [2]
    for i in range(1, BANDS+1):
        edges.append(max(edges[-1]+1, round(2*(min(16000, rate*.48)*N/rate/2)**(i/BANDS))))
    # Recover only the positive bins used by the 48 bars.
    weights = [-.5j*complex(math.cos(2*math.pi*k/N), -math.sin(2*math.pi*k/N))
               for k in range(edges[-1])]
    return order, window, stages, weights, edges


def spectrum(samples, rate):
    order, window, stages, weights, edges = plan(rate)
    a = [complex(samples[i]*window[i], samples[i+1]*window[i+1]) for i in order]
    for roots in stages:
        span = len(roots)
        for start in range(0, N//2, span*2):
            for k, root in enumerate(roots):
                i = start+k
                t = root*a[i+span]
                a[i], a[i+span] = a[i]+t, a[i]-t
    bins = []
    for k, factor in enumerate(weights):
        x, y = a[k], a[-k].conjugate()
        bins.append(abs(.5*(x+y) + factor*(x-y)))
    return [max(0., min(1., (20*math.log10(max(bins[l:r])*4/N+1e-8)+72)/72))
            for l, r in zip(edges, edges[1:])]


def call(obj, index, types, *args):
    hr = method(obj, index, *types)(obj, *args)
    if hr < 0:
        raise OSError(f"WASAPI {hr & 0xffffffff:08X}")
    return hr


class Loopback:
    def __init__(self):
        self.ole = C.WinDLL("ole32")
        self.objects = []
        self.initialized = False
        self.retry = 0
        self.levels = [0.]*BANDS
        self.samples = deque(maxlen=N)

    def acquire(self):
        p = Ptr()
        self.objects.append(p)
        return p

    def open(self):
        ole = self.ole
        hr = ole.CoInitializeEx(None, 0)
        self.initialized = hr >= 0
        if hr < 0 and hr != -2147417850:
            raise OSError("COM unavailable")
        enum, endpoint, client, capture = [self.acquire() for _ in range(4)]
        create = bind(ole, "CoCreateInstance", C.c_long, Ptr, Ptr, U32, Ptr, OUT)
        if create(guid("BCDE0395-E52F-467C-8E3D-C4579291692E"), None, 1,
                  guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), byref(enum)) < 0:
            raise OSError("No audio endpoint")
        call(enum, 4, (U32,U32,OUT), 0, 1, byref(endpoint))
        call(endpoint, 3, (Ptr,U32,Ptr,OUT), guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"),
             23, None, byref(client))
        fmt = Ptr()
        call(client, 8, (OUT,), byref(fmt))
        try:
            def word(offset):
                return C.c_uint16.from_address(fmt.value+offset).value
            self.channels = word(2)
            self.rate = U32.from_address(fmt.value+4).value
            kind = word(24) if word(0) == 65534 and word(16) >= 22 else word(0)
            self.dtype, self.scale = {(3,32):(C.c_float,1), (1,16):(C.c_int16,32768),
                                      (1,32):(C.c_int32,2147483648)}.get((kind,word(14)), (None,0))
            if not self.dtype or not 1 <= self.channels <= 32 or word(12)!=self.channels*C.sizeof(self.dtype):
                raise OSError("Unsupported mix format")
            call(client, 3, (U32,U32,C.c_int64,C.c_int64,Ptr,Ptr), 0, 0x20000, 5000000, 0, fmt, None)
        finally:
            ole.CoTaskMemFree(fmt)
        call(client, 14, (Ptr,OUT), guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317"), byref(capture))
        call(client, 10, ())
        self.last = time.monotonic()

    def close(self):
        for obj in reversed(self.objects):
            if obj:
                method(obj, 2, result=U32)(obj)
        self.objects.clear()
        if self.initialized:
            self.ole.CoUninitialize()
            self.initialized = False
        self.samples.clear()
        self.levels = [0.]*BANDS

    def read(self):
        now = time.monotonic()
        if now < self.retry:
            return None
        try:
            if not self.objects:
                self.open()
            capture = self.objects[-1]
            data, count, flags = Ptr(), U32(), U32()
            chunks = deque()
            total = 0
            for _ in range(96):
                hr = call(capture, 3, (OUT,C.POINTER(U32),C.POINTER(U32),Ptr,Ptr),
                          byref(data), byref(count), byref(flags), None, None)
                if hr == 0x8890001:
                    break
                if not count.value:
                    break
                try:
                    n = min(N,count.value)
                    length = n*self.channels*C.sizeof(self.dtype)
                    offset = (count.value-n)*self.channels*C.sizeof(self.dtype)
                    buf = bytes(length) if flags.value & 2 else C.string_at(data.value+offset,length)
                    chunks.append((n,buf))
                    total += n
                    while total-chunks[0][0] >= N:
                        total -= chunks.popleft()[0]
                finally:
                    call(capture, 4, (U32,), count)
            if chunks:
                self.last = now
                for n,buf in chunks:
                    values = memoryview(buf).cast('f' if self.dtype is C.c_float else 'h' if self.scale==32768 else 'i')
                    if self.channels == 1:
                        self.samples.extend(values)
                    else:
                        self.samples.extend((x+y)*.5 for x,y in zip(values[::self.channels], values[1::self.channels]))
            elif now-self.last > .15:
                self.samples.clear()
                if now-self.last > 5:
                    self.close()
            levels = [0.]*BANDS
            if len(self.samples)==N and any(self.samples):
                levels = spectrum([x/self.scale for x in self.samples], self.rate)
            self.levels = [max(x, old*.68) for x,old in zip(levels,self.levels)]
            return self.levels
        except (OSError, ValueError, TypeError, OverflowError):
            self.close()
            self.retry = now+3
            return None
