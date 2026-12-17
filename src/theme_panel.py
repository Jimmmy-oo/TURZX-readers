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
if not FULL_ASSET.exists() and (FULL_ASSET.parent.parent / "_internal" / FULL_ASSET.name).is_file():
    FULL_ASSET = FULL_ASSET.parent.parent / "_internal" / FULL_ASSET.name
    ASSET = FULL_ASSET.with_name(ASSET.name)
FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

_video_lock = Lock()

@lru_cache(maxsize=1)
def animation(full=False):
    return Image.open(FULL_ASSET if full else ASSET)

@lru_cache(maxsize=1)
def preview_art(full):
    # The panel plays H.264. Only the first frame is needed for the desktop.
    with Image.open(FULL_ASSET if full else ASSET) as source:
        return source.convert("RGB")


def clear_background():
    preview_art.cache_clear()
    animation.cache_clear()


@lru_cache(maxsize=12)
def font(size, bold=False):
    from installation import system_font
    return ImageFont.truetype(system_font(FONT_DIR,bold), size)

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
        kernel = C.windll.kernel32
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

def current_lyric(draw, left, width, text, sung):
    if width == 1280:
        lyric_text(draw, left + 174, 316, text, "#f4fbff", sung, top=36)
    else:
        lyric_text(draw, left + 361, 540, text, "#f4fbff", sung)


@lru_cache(maxsize=96)
def label_mask(value, size, bold, anchor, stroke):
    # Only cache monochrome glyphs, never a full frame or book text.
    face = font(size, bold)
    x0, y0, x1, y1 = face.getbbox(value, anchor=anchor, stroke_width=stroke)
    mask = Image.new("L", (x1-x0+4, y1-y0+4))
    ImageDraw.Draw(mask).text((2-x0, 2-y0), value, font=face, anchor=anchor,
                              stroke_width=stroke, fill=255)
    return mask, x0-2, y0-2


def gauge_label(draw, x, y, value, size, bold, anchor, ink, navy, stroke=1):
    for width, color in ((stroke,navy),(0,ink)):
        mask, left, top = label_mask(value, size, bold, anchor, width)
        draw.bitmap((x+left,y+top), mask, fill=color)


def draw_dial(image, left, width, metrics=None, frame=0, *, background=True, lyrics=None, group=None):
    metrics = metrics or Readings()
    if background:
        with _video_lock:
            if frame == 0:
                animation.cache_clear()
                art = preview_art(width == 1920)
            else:
                preview_art.cache_clear()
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
        pen, dx, dy = group(label, label+" 占用", draw) if group else (draw, 0, 0)
        if pen:
            gauge_label(pen, left+x+dx, y+dy, percent(value), 56, True, "mm", white, navy, 2)
            gauge_label(pen, left+x+dx, y+48+dy, label, 19, False, "mm", cyan, navy)
    pen, dx, dy = group("arc", "GPU 圆弧", draw) if group else (draw, 0, 0)
    arc = (left + 956+dx, 148+dy, left + 1140+dx, 332+dy)
    if metrics.gpu and pen:
        pen.arc(arc, start=100, end=100 + 330 * metrics.gpu / 100, fill="#a91ecc", width=6)
    if frame is not None and pen:
        angle = (frame * 9) % 360
        pen.arc(arc, start=angle, end=angle + 26, fill="#5ceefa", width=5)

    gpu_name = metrics.gpu_name.removeprefix("NVIDIA GeForce ") if metrics.gpu_name else "GPU"
    if width == 1920:
        draw_full_data(draw, metrics, gpu_name, cyan, white, navy, lyrics, group)
        return
    if lyrics:
        current, upcoming, sung = lyrics
        current_lyric(draw, left, width, current, sung)
        lyric_text(draw, left + 1106, 316, upcoming, "#acc4e7", top=36)
    else:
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

@lru_cache(maxsize=6)
def lyric_mask(value, width, size):
    face = font(size, True)
    height = size+16
    length = face.getlength(value)
    if length <= 0:
        return None, 0
    original = int(length)+6
    mask = Image.new("L", (original, height))
    ImageDraw.Draw(mask).text((3, height//2), value, font=face, anchor="lm", fill=255)
    if original > width:
        mask = mask.resize((width, height), Image.Resampling.LANCZOS)
    return mask, original


@lru_cache(maxsize=8)
def prefix_width(size, text):
    return font(size, True).getlength(text)


def lyric_text(draw, center, width, value, color, sung=0, *, top=40, size=28):
    if not value:
        return
    value = value[:512]
    mask, original = lyric_mask(value, width, size)
    if mask is None:
        return
    point_size = size
    size, height = mask.size
    x = center - size//2
    draw.bitmap((x, top), mask, fill=color)
    if sung > 0:
        n = min(int(sung), len(value))
        a = prefix_width(point_size, value[:n])
        b = prefix_width(point_size, value[:n+1])
        cut = size if n == len(value) else round(size * (3+a+(b-a)*(sung-n)) / original)
        if cut:
            draw.bitmap((x, top), mask.crop((0, 0, cut, height)), fill="#24efff")


def draw_full_data(draw, metrics, gpu_name, cyan, white, navy, lyrics=None, group=None):
    extra = metrics.extra or ExtraReadings()

    def text(x, y, value, size=20, *, bold=False, ink=cyan, anchor="lt"):
        pen, dx, dy = group(f"{x},{y}", value, draw) if group else (draw, 0, 0)
        if pen:
            gauge_label(pen, x+dx, y+dy, value, size, bold, anchor, ink, navy)

    def meter(label, value, x, y, bar_x, width=170):
        pen, dx, dy = group(label, label+" 进度条", draw) if group else (draw, 0, 0)
        if not pen:
            return
        x, y, bar_x = x+dx, y+dy, bar_x+dx
        gauge_label(pen,x,y,label,16,True,"lt",cyan,navy)
        pen.rounded_rectangle((bar_x, y + 1, bar_x + width, y + 14), 3,
                               fill="#112641", outline="#39728a")
        gauge_label(pen,bar_x+width+5,y,percent(value),13,False,"lt",cyan,navy)
        if value is not None:
            fill = round((width - 4) * max(0, min(100, value)) / 100)
            if fill > 0:
                pen.rectangle((bar_x + 2, y + 4, bar_x + 1 + fill, y + 11), fill="#50e5f6")

    if lyrics:
        current, upcoming, sung = lyrics
        current_lyric(draw, 0, 1920, current, sung)
        lyric_text(draw, 1550, 484, upcoming, "#acc4e7")
    else:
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
    temperature = getattr(metrics,"cpu_temp",None)
    text(281, 304, "—" if temperature is None else f"{temperature:.0f}°C", 25, bold=True)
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
