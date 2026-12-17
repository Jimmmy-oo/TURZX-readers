"""Read 8.8-inch TURZX theme data and render its local assets."""
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import io
import math
import ntpath
import os
import shutil
import struct
from datetime import datetime
import subprocess

from PIL import Image, ImageDraw, ImageFont
from native_text import draw_text
import nrbf

LANDSCAPE = (1920, 480)
PORTRAIT = (480, 1920)
THEME_LIMIT = 20 * 1024 * 1024
WINDOWS_FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


class ThemeRecords(nrbf.NRBFParser):
    """Bound the specific NRBF record shapes present in the theme files."""
    def __init__(self, data):
        super().__init__(data)
        self.resolve_budget = 100_000

    def _read_class_info(self):
        object_id, name, count = self._i32(), self._lps(), self._i32()
        if not 0 <= count <= 512:
            raise ValueError("主题字段数超出限制。")
        return object_id, name, [self._lps() for _ in range(count)]

    def _read_array_single_primitive(self):
        object_id, length, kind = self._i32(), self._i32(), self._u8()
        value = self.read_primitives(length, kind)
        self.objects[object_id] = value
        return value

    def read_primitives(self, length, kind):
        if kind == 2 and 0 <= length <= THEME_LIMIT:  # System.Byte[]
            value = self._f.read(length)
            if len(value) == length:
                return value
        if kind != 2 and 0 <= length <= 4096:
            return [self._primitive(kind) for _ in range(length)]
        raise ValueError("主题的图像或数据数组无效。")

    def _read_binary_array(self):
        object_id, array_type, rank = self._i32(), self._u8(), self._i32()
        if array_type not in (0, 1) or rank != 1:
            raise ValueError("主题使用了不支持的数组格式。")
        length, kind = self._i32(), self._u8()
        primitive = self._u8() if kind in (0, 7) else None
        if kind in (3, 4):
            self._lps()
            if kind == 4:
                self._i32()
        value = self.read_primitives(length, primitive) if kind == 0 else self._read_array_elements(length)
        self.objects[object_id] = value
        return value

    def _read_array_elements(self, length):
        if not 0 <= length <= 8192:
            raise ValueError("主题对象数组过大。")
        values = []
        while len(values) < length:
            offset = self._f.tell()
            record = self._u8()
            if record in (13, 14):
                count = self._u8() if record == 13 else self._i32()
                if not 1 <= count <= length - len(values):
                    raise ValueError("主题对象数组长度不匹配。")
                values.extend([None] * count)
            else:
                self._f.seek(offset)
                values.append(self._read_inline_value())
        return values

    def _resolve(self, value):
        self.resolve_budget -= 1
        if self.resolve_budget <= 0:
            raise ValueError("主题的对象引用过多。")
        return super()._resolve(value)


def field(record, name, default=None):
    if not isinstance(record, dict):
        return default
    key = f"<{name}>k__BackingField"
    for prefix in ("", "GraphItem+", "GraphImage+"):
        if prefix + key in record:
            return record[prefix + key]
    return default


def number(value, default, low=-4096, high=4096):
    if isinstance(value, (float, int)) and math.isfinite(value):
        return max(low, min(high, int(value)))
    return default


def bitmap(record):
    data = record.get("Data") if isinstance(record, dict) else None
    if not isinstance(data, bytes):
        return None
    with Image.open(io.BytesIO(data), formats=("PNG", "BMP", "JPEG", "GIF")) as image:
        if max(image.size) > 4096 or image.width * image.height > 4_000_000:
            raise ValueError("主题内嵌图片尺寸过大。")
        return image.convert("RGBA")


def package_roots(root):
    return (root, root / "88inchtheme")


def catalog(root):
    themes = {}
    for package in package_roots(root):
        for path in sorted((package / "theme" / "4801920").glob("*.turtheme"),
                           key=lambda item: item.name.casefold()):
            themes.setdefault(path.stem, path)
    return themes


def media_for(theme_file, references):
    directory = theme_file.parents[2] / "video" / "4801920"
    files = {p.name.casefold(): p for p in directory.iterdir()
             if p.is_file() and p.suffix.lower() in (".mp4", ".h264")} if directory.is_dir() else {}
    for reference in references:
        if not isinstance(reference, str):
            continue
        name = ntpath.basename(reference).casefold()
        for candidate in (name, name + ".h264", name.removesuffix(".h264")):
            if candidate in files:
                return files[candidate]
    return None


# System.Drawing known colors used by this theme format in addition to ARGB values.
KNOWN_COLORS = {
    35: "#000000", 37: "#0000ff", 66: "#ff1493", 95: "#d3d3d3",
    140: "#800080", 141: "#ff0000", 150: "#c0c0c0", 164: "#ffffff",
}


def color(record, default="#ffffff", alpha=None):
    if not isinstance(record, dict):
        result = hex_rgba(default)
    elif record.get("state") == 2:
        argb = record.get("value", 0) & 0xffffffff
        result = (argb >> 16 & 255, argb >> 8 & 255, argb & 255, argb >> 24 or 255)
    else:
        result = hex_rgba(KNOWN_COLORS.get(record.get("knownColor"), default))
    return result if alpha is None else (*result[:3], number(alpha, 255, 0, 255))


def hex_rgba(hex_color):
    return (*bytes.fromhex(hex_color.lstrip("#")), 255)


@lru_cache(maxsize=24)
def typeface(name, size, bold):
    family = name.lower()
    if "bahn" in family:
        candidates = ("bahnschrift.ttf",)
    elif "arial" in family:
        candidates = ("arialbd.ttf" if bold else "arial.ttf",)
    elif "mono" in family or "digital" in family or "consolas" in family:
        candidates = ("consolab.ttf" if bold else "consola.ttf",)
    else:
        candidates = ()
    for candidate in (*candidates, "msyhbd.ttc" if bold else "msyh.ttc", "segoeui.ttf"):
        try:
            return ImageFont.truetype(str(WINDOWS_FONTS / candidate), size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def readings(metrics, cpu_name):
    m = metrics
    e = m.extra if m else None
    ram_used = m.ram_used if m else None
    ram_total = m.ram_total if m else None
    gpu_used = m.vram_used if m else None
    gpu_total = m.vram_total if m else None
    return {
        "CPULOAD": (m.cpu if m else None, "%", 100),
        "CPUTEMP": (getattr(m,"cpu_temp",None), "°C", 100),
        "CPUPWR": (getattr(m,"cpu_watts",None), " W", 100),
        "CPUCLOCK": (e.cpu_mhz if e else None, " MHz", 6000),
        "CPUMODEL": (cpu_name, "", 1),
        "RAMLOAD": (m.ram if m else None, "%", 100),
        "RAM_GB": (ram_used, "G", ram_total),
        "RAM": (round(1024 * ram_used) if ram_used is not None else None, "M",
                1024 * ram_total if ram_total else None),
        "RAMVALID": (round(1024 * (ram_total - ram_used)) if ram_total is not None and ram_used is not None
                     else None, "M", 1024 * ram_total if ram_total else None),
        "GPULOAD": (m.gpu if m else None, "%", 100),
        "GPUTEMP": (m.gpu_temp if m else None, "°C", 100),
        "GPUCLOCK": (m.gpu_mhz if m else None, " MHz", 3200),
        "GPUMODEL": (m.gpu_name if m else None, "", 1),
        "GPUPWR": (m.gpu_watts if m else None, " W", 100),
        "GPURAM": (round(1024 * gpu_used) if gpu_used is not None else None, "M",
                   1024 * gpu_total if gpu_total else None),
        "GPURAMLOAD": (round(100 * gpu_used / gpu_total) if gpu_used is not None and gpu_total else None, "%", 100),
        "TIME": (e.clock if e else None, "", 1),
        "VOLUME": (e.volume if e else None, "%", 100),
        "DISK_C": (e.disk_c if e else None, "%", 100),
        "DISK_D": (e.disk_d if e else None, "%", 100),
        "UPSPEED": (format_rate(e.upload) if e else None, "", 1),
        "DOWNDSPEED": (format_rate(e.download) if e else None, "", 1),
    }


def calendar_value(sensor, pattern):
    now = datetime.now()
    if sensor == "DAY":
        if pattern == "Day_en":
            return ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[now.weekday()]
        return "星期" + "一二三四五六日"[now.weekday()]
    if pattern == "M_en":
        return "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[now.month-1]
    formats = {"Y": "%Y", "D": "%d", "M": "%m", "MM": "%m", "d": "%d", "dd": "%d", "yyyy": "%Y",
               "yyyy-MM-dd": "%Y-%m-%d", "M/d": "%m/%d", "MM/dd": "%m/%d"}
    return now.strftime(formats.get(pattern, "%Y-%m-%d"))


def format_rate(value):
    if value is None:
        return None
    return f"{value / 1048576:.1f} MB/s" if value >= 1048576 else f"{value / 1024:.1f} KB/s"


@dataclass(slots=True)
class Layer:
    kind: str
    xy: tuple
    settings: dict
    image: Image.Image | None = None
    key: str = ""
    hidden: bool = False


class Theme:
    summary_offset = (0,0,False)
    def __init__(self, path):
        with path.open("rb") as stream:
            raw = stream.read(THEME_LIMIT + 1)
        if not raw or len(raw) > THEME_LIMIT:
            raise ValueError("主题文件大小超出限制。")
        self.signature = sha256(raw).hexdigest()
        try:
            root = ThemeRecords(raw).parse()
        except (IndexError, KeyError, TypeError, RecursionError, struct.error) as error:
            raise ValueError("无法读取 TURZX 主题结构。") from error
        package = path.parents[2]
        app_directory = package.parent if package.name.casefold() == "88inchtheme" else package
        self.font_directory = app_directory / "theme-fonts"
        self.size = field(root, "width"), field(root, "height")
        if self.size not in (LANDSCAPE, PORTRAIT):
            raise ValueError("请选择 8.8 英寸的 1920×480 或 480×1920 主题。")
        graph = field(root, "GraphList", {})
        objects = graph.get("Collection`1+items", []) if isinstance(graph, dict) else []
        if not isinstance(objects, list) or len(objects) > 160:
            raise ValueError("主题图层数量无效。")
        root_video = [field(root, key) for key in ("videoName", "videoPath", "o_videoPath", "videoTargetPath")]
        root_video += [field(x, "FilePath") for x in objects if field(x, "TypeName") == "Animation"]
        self.media = media_for(path, root_video)
        self.missing_media = self.media is None and any(isinstance(x, str) and x for x in root_video)
        self.background = Image.new("RGBA", self.size, (0, 0, 0, 255))
        self.layers = []
        self.chart_values = {}
        self.chart_second = None
        self.poster = None
        has_background = False
        decorations = []
        for index, item in enumerate(objects):
            if not isinstance(item, dict) or field(item, "hide"):
                continue
            kind = field(item, "TypeName")
            if kind not in ("Animation", "Image", "Text", "Data", "Chart", "StatuBar", "ArchBar", "Clock"):
                continue
            x = number(field(item, "posX"), 0)
            y = number(field(item, "posY"), 0)
            picture = bitmap(field(item, "bitmap")) if kind in ("Animation", "Image", "Clock") else None
            if kind == "Animation":
                if picture is not None:
                    self.background.alpha_composite(picture, (x, y))
                    has_background = True
                continue
            if kind == "Image" and self.media is None:
                if picture is not None:
                    if picture.width < self.size[0] or picture.height < self.size[1]:
                        decorations.append(Layer(kind,(x,y),{},picture,str(index)))
                        continue
                    self.background.alpha_composite(picture, (x, y))
                    has_background = True
                continue
            cfg = {k: v for k, v in item.items() if not any(tag in k for tag in
                   ("bitmap", "Bitmap", "AcceptDataList", "crop"))}
            self.layers.append(Layer(kind, (x, y), cfg, picture, str(index)))
        self.layers[:0] = decorations
        if not has_background:
            self.poster = bitmap(field(root, "themePic"))
            if self.media is None and self.poster is not None and not self.layers:
                self.background.alpha_composite(self.poster)
        self.background = self.background.convert("RGB")
        self.foreground_start = next(
            (index for index, layer in enumerate(self.layers) if layer.kind not in ("Image", "Text")),
            len(self.layers),
        )
        self.has_live_layers = self.foreground_start < len(self.layers)

    def apply_layout(self, edits):
        # Always start from a freshly parsed theme. Rotate deltas back into its
        # authored coordinates before the normal landscape and wire transforms.
        self.summary_offset = edits.get("summary", (0,0,False))
        baked = []
        for i, layer in enumerate(self.layers):
            if layer.key not in edits:
                continue
            dx, dy, layer.hidden = edits[layer.key]
            if self.size == PORTRAIT:
                dx, dy = dy, -dx
            layer.xy = layer.xy[0]+dx, layer.xy[1]+dy
            if i < self.foreground_start:
                baked.append((layer.key, dx, dy, layer.hidden))
        if baked:
            self.signature = sha256((self.signature+repr(baked)).encode()).hexdigest()

    def landscape(self, image):
        if self.size == PORTRAIT:
            return image.transpose(Image.Transpose.ROTATE_270)
        return image

    def decoration(self):
        image = Image.new("RGBA", self.size)
        draw = ImageDraw.Draw(image)
        for layer in self.layers[:self.foreground_start]:
            self.draw_layer(image, draw, layer, {}, None)
        return image

    def poster_frame(self):
        image = self.background.convert("RGBA")
        image.alpha_composite(self.decoration())
        return self.landscape(image)

    def render(self, metrics, cpu_name, *, background=None, overlay=False, second=None):
        values = readings(metrics, cpu_name)
        image = (Image.new("RGBA", self.size) if overlay else
                 (background if background is not None else self.background).convert("RGBA"))
        draw = ImageDraw.Draw(image)
        layers = self.layers[self.foreground_start:] if overlay else self.layers
        for layer in layers:
            self.draw_layer(image, draw, layer, values, second)
        self.chart_second = second
        image = self.landscape(image)
        if not self.has_live_layers:
            self.draw_summary(image,values)
        return image

    def draw_summary(self,image,values):
        dx,dy,hidden = self.summary_offset
        if hidden:
            return
        draw = ImageDraw.Draw(image)
        face = typeface("",24,False)
        labels = []
        for label,key in (("CPU","CPULOAD"),("内存","RAMLOAD"),
                          ("GPU","GPULOAD"),("显卡温度","GPUTEMP")):
            value,unit,_ = values[key]
            labels.append(f"{label}  {value}{unit}" if value is not None else f"{label}  —")
        text = "    ".join(labels)
        right,bottom = LANDSCAPE[0]-24+dx,LANDSCAPE[1]-20+dy
        width = round(draw.textlength(text,font=face))
        draw.rounded_rectangle((right-width-30,bottom-41,right,bottom),
                               radius=6,fill=(13,23,38,230))
        draw.text((right-15,bottom-9),text,anchor="rb",font=face,fill="#d4ecff")

    def draw_layer(self, image, draw, layer, values, second):
        if layer.hidden:
            return
        kind, (x, y), cfg = layer.kind, layer.xy, layer.settings
        if kind == "Image":
            if layer.image:
                image.alpha_composite(layer.image, (x, y))
            return
        data = field(cfg, "m_data")
        key = field(data, "DataName", "")
        sensor = str(key).upper()
        subname = field(data, "SubName")
        if sensor in ("DRVLOAD", "HDDUSED"):
            sensor = "DISK_" + (subname.upper() if isinstance(subname, str) else "")
        value, suffix, maximum = values.get(sensor, (None, "", 1))
        if sensor in ("DATE", "DAY"):
            value = calendar_value(sensor, subname)
        if sensor == "TIME" and subname == "h:m" and isinstance(value,str):
            value = ":".join(value.split(":")[:2])
        if sensor in ("CPUTEMP","GPUTEMP") and value is not None and field(cfg, "fahrenheit"):
            value, suffix = round(value * 1.8 + 32), "°F"
        elif sensor=="CPUTEMP" and value is not None:
            value=round(value)
        rate = max(0, min(1, value / maximum)) if isinstance(value, (float, int)) and maximum else 0
        if kind in ("Text", "Data"):
            style = field(cfg, "fontConfig")
            if kind == "Text" or key == "StaticText":
                value = (data.get("_Value") or field(data, "ValueWithUnit")) if isinstance(data, dict) else None
                suffix = ""
            if value is None:
                text = "—"
            else:
                text = str(value)[:120] + (suffix if field(data, "ShowUnit") else "")
            family = str(field(style, "name", ""))
            size = number(field(style, "size"), 24, 7, 250)
            bold = bool(field(style, "isBold"))
            align = number(field(field(style, "alignment"), "index"), 0, 0, 2)
            ink = color(field(style, "color"))
            try:
                draw_text(image, (x, y), self.font_directory, family, size, bold, align, ink, text)
            except OSError:
                # Keep the point size and ascender anchor if a font cannot load in GDI+.
                face = typeface(family, round(size * 4 / 3), bold)
                draw.text((x, y), text, font=face, fill=ink, anchor=("la", "ma", "ra")[align])
            return
        if kind == "Clock":
            if layer.image:
                angle = number(field(cfg, "endAngle"), 360) * rate + number(field(cfg, "angle"), 0)
                rotated = layer.image.rotate(-angle, Image.Resampling.BICUBIC)
                image.alpha_composite(rotated, (x, y))
            return
        front = color(field(cfg, "FrontColor"), "#54bde2", field(cfg, "FrontAlpha"))
        back = color(field(cfg, "BackColor"), "#1c2832", field(cfg, "BackAlpha"))
        if kind == "ArchBar":
            diameter = number(field(cfg, "diameter"), 80, 2, 1920)
            start = number(field(cfg, "startPer"), 0)
            span = number(field(cfg, "totalAngel"), 360, 1, 360)
            width = number(field(cfg, "archWidth"), 3, 1, diameter)
            box = (x, y, x + diameter, y + diameter)
            if field(cfg, "fillBack"):
                draw.arc(box, start, start + span, fill=back, width=width)
            if rate:
                draw.arc(box, start, start + span * rate, fill=front, width=width)
            return
        width = number(field(cfg, "width", cfg.get("_width")), 100, 1, 1920)
        height = number(field(cfg, "height", cfg.get("_height")), 12, 1, 1920)
        if kind == "StatuBar":
            if field(cfg, "fillBack"):
                draw.rectangle((x, y, x + width - 1, y + height - 1), fill=back)
            if rate:
                if field(cfg, "direction") in (1, 3):
                    draw.rectangle((x, y + height - max(1, round(height * rate)), x + width - 1, y + height - 1), fill=front)
                else:
                    draw.rectangle((x, y, x + max(1, round(width * rate)) - 1, y + height - 1), fill=front)
        if kind == "Chart":
            points = self.chart_values.setdefault(layer.xy, deque(maxlen=40))
            if not points or second != self.chart_second:
                points.append(rate)
            if len(points) > 1:
                line = [(x + j * width / (len(points) - 1), y + height * (1 - level))
                        for j, level in enumerate(points)]
                draw.line(line, fill=color(field(cfg, "LineColor"), "#54bde2"),
                          width=number(field(cfg, "lineWidth"), 1, 1, 10))


def find_ffmpeg(root):
    bundled = root / "tools" / "ffmpeg.exe"
    found = str(bundled) if bundled.is_file() else shutil.which("ffmpeg")
    if not found:
        raise OSError("找不到 FFmpeg，本地动画需要 tools\\ffmpeg.exe。")
    return found


def source_filter(size):
    w, h = size
    orientation = "landscape" if w > h else "portrait"
    # Horizontal themes in the vendor pack store portrait video a quarter-turn
    # clockwise from the authored canvas. Correct that before laying out text.
    turn = "cclock" if size == LANDSCAPE else "clock"
    return (f"transpose={turn}:passthrough={orientation},"
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")


def ffmpeg_prefix(exe):
    return [exe, "-hide_banner", "-loglevel", "error", "-nostdin", "-threads", "2",
            "-filter_threads", "1", "-protocol_whitelist", "file,pipe"]


def cache_video(root, theme, flip):
    digest = sha256(theme.signature.encode("ascii"))
    digest.update(b"wire-v6-flip" if flip else b"wire-v6-normal")
    if theme.media:
        with theme.media.open("rb") as stream:
            while block := stream.read(262144):
                digest.update(block)
    folder = root / ".theme-cache"
    folder.mkdir(exist_ok=True)
    asset = folder / f"theme-{digest.hexdigest()[:20]}.h264"
    if asset.is_file() and 0 < asset.stat().st_size < 24_000_000:
        from cache_policy import touch
        touch(asset)
        return asset
    argv = ffmpeg_prefix(find_ffmpeg(root))
    decoration = theme.decoration()
    poster_data = None
    if theme.media:
        argv += ["-i", str(theme.media)]
        filters = source_filter(theme.size)
        rotation = ("transpose=clock" if flip else "transpose=cclock") if theme.size == LANDSCAPE else ("hflip,vflip" if flip else "null")
        if decoration.getbbox():
            with io.BytesIO() as stream:
                decoration.save(stream, "PNG")
                poster_data = stream.getvalue()
            argv += ["-f", "image2pipe", "-i", "pipe:0", "-filter_complex",
                     f"[0:v]{filters}[bg];[bg][1:v]overlay=eof_action=repeat,{rotation},framerate=fps=32"]
        else:
            argv += ["-vf", f"{filters},{rotation},framerate=fps=32"]
    else:
        rotation = Image.Transpose.ROTATE_270 if flip else Image.Transpose.ROTATE_90
        with io.BytesIO() as stream:
            theme.poster_frame().transpose(rotation).save(stream, "PNG")
            poster_data = stream.getvalue()
        argv += ["-f", "image2pipe", "-framerate", "1", "-i", "pipe:0",
                 "-vf", "tpad=stop_mode=clone:stop_duration=2,fps=6", "-t", "2"]
    staging = asset.with_suffix(".part")
    try:
        subprocess.run([*argv, "-an", "-threads", "2", "-c:v", "libx264", "-preset", "veryfast",
                        "-pix_fmt", "yuv420p", "-profile:v", "baseline", "-crf", "24",
                        "-x264-params", "aud=1", "-maxrate", "2200k", "-bufsize", "4400k", "-f", "h264", "-y", str(staging)],
                       input=poster_data, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       check=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        if not 0 < staging.stat().st_size < 24_000_000:
            raise OSError("主题视频超过小屏 SD 卡播放限制。")
        staging.replace(asset)
    except (subprocess.SubprocessError, OSError) as error:
        raise OSError("主题无法转换为小屏的 SD 动画。") from error
    finally:
        staging.unlink(missing_ok=True)
    return asset


class LocalVideo:
    def __init__(self, root, theme):
        self.size = theme.size
        self.process = subprocess.Popen(
            [*ffmpeg_prefix(find_ffmpeg(root)), "-stream_loop", "-1", "-i", str(theme.media),
             "-an", "-vf", f"{source_filter(self.size)},fps=8", "-f", "rawvideo", "-pix_fmt",
             "rgb24", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def frame(self):
        length = self.size[0] * self.size[1] * 3
        data = self.process.stdout.read(length)
        return Image.frombytes("RGB", self.size, data) if len(data) == length else None

    def close(self):
        self.process.terminate()
        self.process.stdout.close()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            self.process.wait()
