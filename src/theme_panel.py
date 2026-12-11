"""Original 魅蓝 CN animation fitted to the reading side of the 8.8-inch panel."""

import ctypes as C
from ctypes import wintypes as W
from functools import lru_cache
import os
from pathlib import Path
import re
import winreg
from threading import Lock

from PIL import Image, ImageDraw, ImageFont

from telemetry import Readings
from full_telemetry import ExtraReadings

NAME = "魅蓝 CN"
FPS = 6
ASSET = Path(__file__).with_name("blue-theme.webp")
FULL_ASSET = Path(__file__).with_name("blue-theme-full.webp")
FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

_video_lock = Lock()

@lru_cache(maxsize=1)
def animation(full=False):
    return Image.open(FULL_ASSET if full else ASSET)

@lru_cache(maxsize=8)
def font(size, bold=False):
    return ImageFont.truetype(str(FONT_DIR / ("msyhbd.ttc" if bold else "msyh.ttc")), size)

@lru_cache(maxsize=1)
def cpu_name():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
    except OSError:
        return "CPU"
    model = re.search(r"(?:\bi[3579]-[0-9A-Z]+|\bRyzen\s+\d\s+[0-9A-Z]+)", name, re.IGNORECASE)
    return model.group(0) if model else "CPU"

class CpuLoad:
    def __init__(self):
        kernel = C.WinDLL("kernel32")
        self.times = kernel.GetSystemTimes
        self.times.argtypes = [C.POINTER(W.FILETIME)] * 3
        self.times.restype = W.BOOL
        self.previous = None
        self.value = None
        self.sample()

    def sample(self):
        idle, kernel, user = W.FILETIME(), W.FILETIME(), W.FILETIME()
        if not self.times(C.byref(idle), C.byref(kernel), C.byref(user)):
            self.value = None
            return self.value
        counters = tuple((item.dwHighDateTime << 32) + item.dwLowDateTime for item in (idle, kernel, user))
        previous, self.previous = self.previous, counters
        if previous is not None:
            idle_delta, kernel_delta, user_delta = (new - old for new, old in zip(counters, previous))
            total = kernel_delta + user_delta
            if total > 0:
                self.value = max(0, min(100, round((total - idle_delta) * 100 / total)))
        return self.value

def percent(value):
    return "—" if value is None else f"{value}%"

def capacity(used, total):
    return "—" if used is None or total is None else f"{used:.1f} / {total:.1f} GB"

def draw_dial(image, left, width, metrics=None, frame=0, *, background=True):
    metrics = metrics or Readings()
    if background:
        with _video_lock:
            video = animation(width == 1920)
            video.seek(frame % video.n_frames)
            art = video.convert("RGB")
        image.paste(art, (left + (width - art.width) // 2, 0))
    left += (width - 1280) // 2
    draw = ImageDraw.Draw(image)
    white, cyan, navy = "#f4fbff", "#67e7f6", "#0a1024"
    for x, y, label, value in ((226, 233, "内存", metrics.ram),
                               (640, 235, "CPU", metrics.cpu),
                               (1049, 231, "GPU", metrics.gpu)):
        draw.text((left + x, y), percent(value), font=font(56, True),
                  anchor="mm", fill=white, stroke_width=2, stroke_fill=navy)
        draw.text((left + x, y + 48), label, font=font(19),
                  anchor="mm", fill=cyan, stroke_width=1, stroke_fill=navy)
    arc = (left + 956, 148, left + 1140, 332)
    if metrics.gpu:
        draw.arc(arc, start=100, end=100 + 330 * metrics.gpu / 100, fill="#a91ecc", width=6)
    if frame is not None:
        angle = (frame * 9) % 360
        draw.arc(arc, start=angle, end=angle + 26, fill="#5ceefa", width=5)

    gpu_name = metrics.gpu_name.removeprefix("NVIDIA GeForce ") if metrics.gpu_name else "GPU"
    if width == 1920:
        draw_full_data(draw, metrics, gpu_name, cyan, white, navy)
        return
    draw.text((left + 24, 31), cpu_name(), font=font(25, True), anchor="lt", fill=cyan)
    draw.text((left + 1254, 31), gpu_name, font=font(23, True), anchor="rt", fill=cyan)
    draw.text((left + 24, 418), "内存  " + capacity(metrics.ram_used, metrics.ram_total),
              font=font(22), anchor="lt", fill=cyan)
    draw.text((left + 1254, 418), "显存  " + capacity(metrics.vram_used, metrics.vram_total),
              font=font(22), anchor="rt", fill=cyan)
    temp = "—" if metrics.gpu_temp is None else f"{metrics.gpu_temp}°C"
    draw.text((left + 1176, 172), "GPU 温度", font=font(17), anchor="lt", fill=cyan)
    draw.text((left + 1176, 205), temp, font=font(33, True), anchor="lt", fill=white,
              stroke_width=1, stroke_fill=navy)



def speed(value):
    if value is None:
        return "—"
    if value >= 1024**2:
        return f"{value / 1024**2:.1f} MB/s"
    return f"{value / 1024:.1f} KB/s"

def draw_full_data(draw, metrics, gpu_name, cyan, white, navy):
    extra = metrics.extra or ExtraReadings()

    def text(x, y, value, size=20, *, bold=False, ink=cyan, anchor="lt"):
        draw.text((x, y), value, font=font(size, bold), anchor=anchor, fill=ink,
                  stroke_width=1, stroke_fill=navy)

    def meter(label, value, x, y, bar_x, width=170):
        text(x, y, label, 16, bold=True)
        draw.rounded_rectangle((bar_x, y + 1, bar_x + width, y + 14), 3,
                               fill="#112641", outline="#39728a")
        text(bar_x + width + 5, y, percent(value), 13)
        if value is not None:
            fill = round((width - 4) * max(0, min(100, value)) / 100)
            if fill > 0:
                draw.rectangle((bar_x + 2, y + 4, bar_x + 1 + fill, y + 11), fill="#50e5f6")

    text(145, 55, "MODEL", 23, bold=True)
    text(262, 55, cpu_name(), 25, bold=True)
    text(1411, 55, "MODEL", 23, bold=True)
    text(1531, 55, gpu_name[:20], 24, bold=True)
    for label, y, usage in (("C", 44, extra.disk_c), ("D", 95, extra.disk_d)):
        text(1904, y, label + " " + percent(usage), 13 if usage == 100 else 14,
             bold=True, anchor="rt")

    text(281, 149, "内存已用", 18, bold=True)
    text(281, 181, capacity(metrics.ram_used, metrics.ram_total), 22, bold=True)
    text(281, 271, "CPU 温度", 18, bold=True)
    text(281, 304, "—", 25, bold=True)
    text(151, 302, "—" if extra.cpu_mhz is None else str(extra.cpu_mhz), 25,
         bold=True, ink=white, anchor="mm")
    text(151, 330, "MHz", 13, anchor="mm")

    text(1542, 149, "GPU 频率", 18, bold=True)
    text(1542, 181, "—" if metrics.gpu_mhz is None else f"{metrics.gpu_mhz} MHz", 25, bold=True)
    text(1542, 271, "GPU 功耗", 18, bold=True)
    text(1542, 304, "—" if metrics.gpu_watts is None else f"{metrics.gpu_watts:.1f} W", 25, bold=True)
    text(1542, 345, "显存 " + capacity(metrics.vram_used, metrics.vram_total), 15)
    text(1778, 302, "—" if metrics.gpu_temp is None else f"{metrics.gpu_temp}°C", 25,
         bold=True, ink=white, anchor="mm")

    memory_load = None
    if metrics.vram_used is not None and metrics.vram_total:
        memory_load = round(100 * metrics.vram_used / metrics.vram_total)
    meter("CPU LOAD", metrics.cpu, 94, 397, 220)
    meter("RAM", metrics.ram, 94, 425, 220)
    text(435, 395, "TIME", 16, bold=True)
    text(435, 422, extra.clock, 21, bold=True)
    meter("VRAM", memory_load, 1330, 397, 1425)
    meter("VOLUME", extra.volume, 1330, 425, 1425)
    text(1643, 396, "UL  " + speed(extra.upload), 18, bold=True)
    text(1643, 425, "DL  " + speed(extra.download), 18, bold=True)
