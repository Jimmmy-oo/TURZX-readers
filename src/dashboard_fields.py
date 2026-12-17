"""User-selected measurements. All positions use upright screen coordinates."""
from collections import deque
import ctypes as C
from dataclasses import dataclass
import re
import shutil
import time

from PIL import Image, ImageDraw
from theme_panel import font

SYSTEM = "Windows"
CORE = "Core Temp"
GPU = "NVIDIA NVML"
KINDS = ("数字","进度条","圆环","曲线")
TIMES = (0.5,1,2,5,10)
COLORS = ("#47E4FF","#FFFFFF","#71F3AD","#FFCA57","#FF7698","#AB9BFF")
FIELDS = {}


def register(category, source, rows):
    for key, title, unit, limit in rows:
        FIELDS[key] = (category,source,title,unit,limit)


register("CPU", "自动", [("cpu_temp","CPU 温度","°C",100)])
register("CPU", "荣耀 EC", [("ec_cpu","CPU 温度 · EC","°C",100)])
register("CPU", CORE, [
    ("core_max","核心最高温","°C",100),("mean","核心平均温","°C",100),
    ("low","核心最低温","°C",100),("cpu_watts","处理器功耗","W",100),
    *((f"core{i}",f"核心 #{i} 温度","°C",100) for i in range(64))])
register("CPU", SYSTEM, [("cpu","使用率","%",100),("cpu_mhz","当前频率","MHz",6000)])
register("GPU", GPU, [
    ("gpu","使用率","%",100),("gpu_temp","核心温度","°C",100),
    ("gpu_mhz","核心频率","MHz",3200),("gpu_watts","显卡功耗","W",100),
    ("vram","显存占用率","%",100),("vram_used","已用显存","GiB",8),
    ("vram_free","可用显存","GiB",8),("vram_total","显存总量","GiB",8)])
register("内存", SYSTEM, [("ram","占用率","%",100),("ram_used","已用","GiB",32),
    ("ram_free","可用","GiB",32),("ram_total","总容量","GiB",32)])
register("硬盘", SYSTEM, [(f"disk_{drive}{suffix}",drive.upper()+" 盘"+title,unit,limit)
    for drive in "cd" for suffix,title,unit,limit in
    [("","占用率","%",100),("_free","可用","GiB",1024),("_used","已用","GiB",1024),("_total","总容量","GiB",1024)]])
register("网络", SYSTEM, [(way+tail,title,unit,limit) for way,title in
    (("upload","上传"),("download","下载")) for tail,unit,limit in (("","KiB/s",10240),("_m","MiB/s",100))])
register("电池", SYSTEM, [("battery","剩余电量","%",100),("remaining","预计续航","min",480)])
register("系统", SYSTEM, [("volume","音量","%",100),("uptime","开机时长","h",24)])


@dataclass(frozen=True, slots=True)
class Binding:
    field: str
    x: int
    y: int
    kind: str = "数字"
    unit: str = "默认"
    places: int = 0
    period: float = 1
    color: str = COLORS[0]
    threshold: float | None = None
    limit: float = 100
    size: int = 25
    hide_missing: bool = False
    prefix: str = ""

    def __post_init__(self):
        if not (self.field in FIELDS and self.kind in KINDS and
                self.unit in ("默认","隐藏","°F") and
                (self.unit != "°F" or FIELDS[self.field][3] == "°C") and
                type(self.period) in (int,float) and self.period in TIMES and
                type(self.places) is int and 0 <= self.places <= 2 and
                type(self.x) is type(self.y) is type(self.size) is int and
                0 <= self.x < 1920 and 0 <= self.y < 480 and 12 <= self.size <= 56 and
                type(self.limit) in (int,float) and 0 < self.limit <= 10000000 and
                (self.threshold is None or type(self.threshold) in (int,float)
                 and 0 <= self.threshold <= 10000000) and
                isinstance(self.prefix,str) and len(self.prefix)<=12 and
                (not self.prefix or self.prefix.isprintable()) and
                type(self.hide_missing) is bool and re.fullmatch("#[0-9a-fA-F]{6}",self.color)):
            raise ValueError("请检查字号、量程、阈值或前缀（最多 12 个字符）。")


class Snapshot:
    def __init__(self, metrics):
        self.metrics = metrics
        self.cache = {}

    def value(self,key):
        m = self.metrics
        if key in ("battery","remaining"):
            if "power" not in self.cache:
                data = (C.c_ubyte * 12)()
                if C.windll.kernel32.GetSystemPowerStatus(C.byref(data)) and not data[1]&128:
                    seconds = int.from_bytes(bytes(data[4:8]),"little")
                    self.cache["battery"] = data[2] if data[2]<=100 else None
                    self.cache["remaining"] = seconds/60 if seconds!=0xffffffff and data[0]==0 else None
                self.cache["power"] = True
            return self.cache.get(key)
        if key == "uptime":
            tick = C.windll.kernel32.GetTickCount64
            tick.restype = C.c_uint64
            return tick()/3600000
        if key.startswith("disk_") and len(key)>6:
            drive = key[5]
            if drive not in self.cache:
                try:
                    self.cache[drive] = shutil.disk_usage(drive+":\\")
                except OSError:
                    self.cache[drive] = None
            disk = self.cache[drive]
            return getattr(disk,key[7:])/2**30 if disk else None
        if m is None:
            return None
        if key.startswith("core") and key[4:].isdigit():
            index = int(key[4:])
            return m.core_temps[index] if index < len(m.core_temps) else None
        if key in ("mean","low"):
            valid = [v for v in m.core_temps if v is not None]
            return (min(valid) if key=="low" else sum(valid)/len(valid)) if valid else None
        if key in ("ram_free","vram_free","vram"):
            prefix = key.split("_")[0]
            used,total = getattr(m,prefix+"_used"), getattr(m,prefix+"_total")
            if used is not None and total:
                return used*100/total if key=="vram" else total-used
            return None
        if key.startswith(("upload","download")):
            rate = getattr(m.extra,key.split("_")[0],None)
            return None if rate is None else rate/(1048576 if key.endswith("_m") else 1024)
        return getattr(m,key,getattr(m.extra,key,None))


def display_value(b,value):
    return value*1.8+32 if value is not None and b.unit=="°F" else value


def sprite(b,value,history=()):
    value = display_value(b,value)
    color = "#FF6459" if value is not None and b.threshold is not None and value>=b.threshold else b.color
    unit = FIELDS[b.field][3] if b.unit=="默认" else "" if b.unit=="隐藏" else b.unit
    text = b.prefix + ("—" if value is None else f"{value:.{b.places}f}"+unit)
    face = font(b.size,True)
    left,top,right,bottom = face.getbbox(text,stroke_width=1)
    w,h = right-left+2,bottom-top+2
    size = max(68,b.size*3)
    if b.kind=="圆环":
        size = max(size,w+24)
        w=h=size
    elif b.kind!="数字":
        w=max(166,w)
        h+=16 if b.kind=="进度条" else 52
    image = Image.new("RGBA",(w,h))
    draw = ImageDraw.Draw(image)
    if value is None and b.hide_missing:
        return image
    ratio = 0 if value is None else min(1,max(0,value/b.limit))
    if b.kind=="圆环":
        draw.ellipse((2,2,w-3,h-3),outline="#364760",width=6)
        if ratio:
            draw.arc((2,2,w-3,h-3),-90,360*ratio-90,fill=color,width=6)
    if b.kind=="进度条":
        draw.rounded_rectangle((0,h-10,w-1,h-2),4,fill="#364760")
        if ratio:
            draw.rectangle((0,h-10,max(0,round(w*ratio)-1),h-2),fill=color)
    if b.kind=="曲线":
        draw.line((0,h-2,w-1,h-2),fill="#53667C")
        previous = None
        for i,v in enumerate(history):
            if v is None:
                previous = None
                continue
            point = (w-2-round((len(history)-i-1)*(w-4)/39),h-3-round(44*min(1,max(0,display_value(b,v)/b.limit))))
            if previous:
                draw.line((previous,point),fill=color,width=3)
            previous = point
    xy = ((w-left-right)//2,(h-top-bottom)//2) if b.kind=="圆环" else (1-left,1-top)
    draw.text(xy,text,font=face,fill=color,stroke_width=1,stroke_fill="#101827")
    return image


def position(b, image, offset):
    return (max(0,min(1920-image.width,b.x+offset[0])),max(0,min(480-image.height,b.y+offset[1])))


class Widgets:
    def __init__(self, bindings, offsets):
        self.active = {k:b for k,b in bindings.items() if not offsets.get(k,(0,0,False))[2]}
        self.offsets = offsets
        self.period = min([1]+[b.period for b in self.active.values()])
        self.serial = 0
        self.due,self.history,self.tiles,self.values = {},{},{},{}

    def update(self, metrics, now=None):
        now = time.monotonic() if now is None else now
        sample = Snapshot(metrics)
        for key,b in self.active.items():
            if now+.005 < self.due.get(key,0):
                continue
            self.due[key] = now+b.period
            value = sample.value(b.field)
            if b.kind=="曲线":
                self.history.setdefault(key,deque(maxlen=40)).append(value)
            elif key in self.values and self.values[key]==value:
                continue
            self.values[key] = value
            self.tiles[key] = sprite(b,value,self.history.get(key,()))
            self.serial += 1

    def draw(self,image):
        for key,tile in self.tiles.items():
            xy = position(self.active[key],tile,self.offsets.get(key,(0,0)))
            if image.mode=="RGBA":
                image.alpha_composite(tile,xy)
            else:
                image.paste(tile,xy,tile)
