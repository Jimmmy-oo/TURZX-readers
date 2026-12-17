"""A low-memory TXT reader for the TURZX 8.8-inch USB screen."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache, partial
import codecs
import io
import zlib
import struct
import json
import queue
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageDraw
from music_panel import render_music, release_music, banner, progress_pixels
import book_cache
import bookshelf
import reading_tools as rt
from ai_status import Watch
import chapters
import live_video
import hotkeys
import sd_theme
import sd_library
import media_import
import theme_panel
from overlay_layers import reading_metrics
from desktop_controls import DesktopControls, single_instance, close_handle
from installation import remote_enabled, reader_icon
from telemetry import Sensors
from fullscreen_theme import FullscreenTheme, Playback
def catalog(directory):
    from vendor_theme import catalog as discover
    return discover(directory)

from reader_health import Health
from turzx_usb import transfers, DeviceUnavailable, close_session, display_image, set_brightness, blank_frame

WIDTH, HEIGHT, PANE = 1920, 480, 640
MIRROR_WIDTH = WIDTH - PANE
MARGIN = 27
TEXT_HEIGHT = 445
FONT_SIZES = (26, 30, 32, 36, 40, 44)
SCROLL_STEPS = tuple(range(2, 10))
DEFAULT_STEP = 5
LINE_HISTORY_LIMIT = 2048
LEGACY_HISTORY_LIMIT = 200
APP_DIR = (Path(sys.executable) if getattr(sys, "frozen", False) else Path(__file__)).parent
STATE = APP_DIR / "reading-progress.json"
BOOK_CACHE = APP_DIR / "reader-cache"
DEFAULT_THEME = "魅蓝 CN（内置）"
CARD_PREFIX = "SD · "
LOOP_THEME = "魅蓝 CN（纯动画 · SD 优先）"
OCEAN_THEME = "海洋馆（纯动画 · SD 优先）"
NO_LINE_START = "”’、。，．·：；！？）》」』】〕〉…—％，。；：?!,.;:%)]}"
NO_LINE_END = "“‘（《「『【〔〈([{"
PALETTES = {
    "羊皮纸": ("#f0e7d7", "#25201b"),
    "白色": ("#ffffff", "#1d1d1d"),
    "黑色": ("#101010", "#eeeeee"),
    "护眼绿": ("#d9e9d3", "#263927"),
}

def ocean_clip(flip):
    asset=APP_DIR/"standby"/("ocean-flip.h264" if flip else "ocean-normal.h264")
    try:
        if asset.is_file() and 0<asset.stat().st_size<24_000_000:
            return asset
    except OSError:
        pass
    return None

def card_videos():
    # Firmware 0029 can omit later files from command 99. Query known assets
    # by path and size; never offer an interrupted transfer as a finished clip.
    found=set(sd_theme.list_videos())
    for flip in (True,False):
        asset=ocean_clip(flip)
        if asset is not None:
            name=sd_theme.video_name(asset)
            if sd_theme.remote_size(sd_theme.video_path(name))==asset.stat().st_size:
                found.add(name)
            else:
                found.discard(name)
    return tuple(sorted(found,key=str.casefold))

def encoding_for(path):
    with path.open("rb") as source:
        prefix = source.read(65536)
    if prefix.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    try:
        codecs.getincrementaldecoder("utf-8-sig")().decode(prefix, final=False)
    except UnicodeDecodeError:
        return "gb18030"
    return "utf-8-sig"

def text_box(size, style):
    """Keep classic margins unless the reader opts into the adaptive grid."""
    spacing = style.spacing
    if not style.enhanced or not spacing:
        return MARGIN, PANE - 2 * MARGIN - 3
    min_margin = 22
    columns = (PANE - 2 * min_margin + spacing) // (size + spacing)
    width = columns * (size + spacing) - spacing
    return (PANE - width) // 2, width


def break_line(text, start, size, style=rt.DEFAULT):
    _, limit = text_box(size, style)
    width = 0
    position = start
    while position < len(text):
        character = text[position]
        if character == "\n":
            return text[start:position], position + 1
        width += rt.cell(size, style, character)[1]
        if width - style.spacing > limit:
            break
        position += 1
    end = max(start + 1, position)
    if end < len(text) and end - start > 2:
        if text[end] in NO_LINE_START or text[end - 1] in NO_LINE_END:
            while end-start>2 and (text[end] in NO_LINE_START or text[end-1] in NO_LINE_END):
                end -= 1
            # Avoid a large hole when a cluster of marks straddles the edge.
            # Keep an isolated stop or a closing quote with its preceding text.
            if (style.enhanced and position - end > 2 and text[position] in "、，。！？：；"
                    and text[position-1] in "、，。！？：；"
                    and position + 1 < len(text) and text[position+1] != "\n"):
                end = position
        elif text[end - 1].isascii() and text[end - 1].isalnum() and text[end].isascii() and text[end].isalnum():
            space = text.rfind(" ", max(start, end - 12), end)
            if space > start:
                end = space + 1
    if end < len(text) and text[end] == "\n":
        return text[start:end], end + 1
    return text[start:end], end

def visible_lines(size,style=rt.DEFAULT):
    return TEXT_HEIGHT // style.pitch(size)


def read_lines(path, encoding, offset, size, limit, style=rt.DEFAULT, skips=(), rule="chapter", *, soft=None):
    """Lay out a short text window and record each wrapped line's seek cookie."""
    if style.smart or style.clean:
        return rt.read_window(path,encoding,offset,size,limit,style,skips,break_line,rule,soft=soft)
    with path.open(encoding=encoding) as book:
        book.seek(offset)
        text = book.read(8192).replace("\t", "\u3000")
        book.seek(offset)
        lines, offsets = [], []
        position = 0
        while position < len(text) and len(lines) < limit:
            offsets.append(book.tell())
            line, end = break_line(text, position, size, style)
            lines.append(line.rstrip())
            if soft is not None:
                soft.append(end < len(text) and text[end-1] != "\n")
            book.read(end - position)
            position = end
        return lines, offsets


def valid_offsets(values, limit):
    return (isinstance(values, list) and 0 < len(values) <= limit
            and all(type(cookie) is int and cookie >= 0 for cookie in values))


def source_position(cookie):
    # The low 64 bits of a TextIOWrapper cookie locate its decoder restart byte.
    return cookie & ((1 << 64) - 1)


@lru_cache(maxsize=1)
def reading_page(lines, size, palette, style=rt.DEFAULT, progress=None, soft=()):
    background, foreground = PALETTES[palette]
    page = Image.new("RGB", (PANE, HEIGHT), background)
    draw = ImageDraw.Draw(page)
    pitch = style.pitch(size)
    top = (HEIGHT - (visible_lines(size,style) - 1) * pitch - size) // 2
    left, width = text_box(size, style)
    for row, line in enumerate(lines):
        target = width if row < len(soft) and soft[row] else None
        rt.draw_line(draw, (left,top+row*pitch), line, size, style, foreground, target)
    if progress is not None:
        color="#73BDD0" if palette=="黑色" else "#537B88"
        draw.rectangle((0,476,PANE-1,478),fill="#39464E" if palette=="黑色" else "#BAC6C4")
        if progress:
            filled=PANE if progress>=1 else max(1,int(progress*PANE))
            draw.rectangle((0,476,filled-1,478),fill=color)
    return page


def render(lines, size, palette, side, metrics=None, theme_frame=0, *, overlay=False,
           lyrics=None, notice="", style=rt.DEFAULT, progress=None, soft=()):
    image = Image.new("RGBA" if overlay else "RGB", (WIDTH, HEIGHT))
    origin = MIRROR_WIDTH if side == "右侧" else 0
    image.paste(reading_page(tuple(lines), size, palette,style,progress,soft), (origin, 0))
    theme_panel.draw_dial(image, 0 if origin else PANE, MIRROR_WIDTH, metrics,
                          theme_frame, background=not overlay, lyrics=lyrics)
    return banner(image, notice, 640 if origin else 1280)


def wire_image(image, flip=False):
    return image.transpose(Image.Transpose.ROTATE_270 if flip else Image.Transpose.ROTATE_90)

def encode_png(image, flip=False):
    image = wire_image(image, flip)
    for colors in (96, 48, 24):
        reduced = image.quantize(colors=colors, method=Image.Quantize.FASTOCTREE).convert("RGBA")
        with io.BytesIO() as stream:
            reduced.save(stream, format="PNG", compress_level=3)
            if stream.tell() <= 524288:
                return stream.getvalue()
    raise ValueError("画面超过屏幕的实时容量。请选择内容较简单的镜像窗口。")

def png_chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(data, zlib.crc32(kind))))


def encode_overlay(image, flip):
    # Rotate only 96 columns at once. PNG filter 0 avoids filtering the
    # mostly transparent telemetry plane. PIL's padded row stride supplies
    # the next row's zero filter byte, except for the final row.
    if image.mode == "RGBA" and image.size == (WIDTH, HEIGHT):
        compressor = zlib.compressobj(1)
        parts = [compressor.compress(b"\0")]
        for offset in range(0, WIDTH, 96):
            x = offset if flip else WIDTH-offset-96
            strip = wire_image(image.crop((x,0,x+96,HEIGHT)), flip)
            raw = strip.tobytes("raw", "RGBA", HEIGHT*4+1)
            if any(raw[HEIGHT*4::HEIGHT*4+1]):
                break
            end = len(raw) - int(offset+96 == WIDTH)
            parts.append(compressor.compress(memoryview(raw)[:end]))
        else:
            parts.append(compressor.flush())
            header = struct.pack(">IIBBBBB", HEIGHT, WIDTH, 8, 6, 0, 0, 0)
            png = (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR",header)
                   + png_chunk(b"IDAT",b"".join(parts)) + png_chunk(b"IEND",b""))
            if len(png) <= 524288:
                return png
    with io.BytesIO() as output:
        wire_image(image, flip).save(output, format="PNG", compress_level=3)
        return output.getvalue()


def encode_live_frame(image, flip):
    frame = wire_image(image.convert("RGBA"), flip)
    with io.BytesIO() as output:
        frame.save(output, "PNG", compress_level=2)
        if output.tell() <= 524288:
            return output.getvalue()
    return encode_png(image, flip)


@dataclass(frozen=True, slots=True)
class ScreenOutput:
    values: tuple
    fullscreen: bool
    flip: bool
    animation: int
    source: tuple | None
    preview: bool
    lyrics: bool = False
    notice: str = ""
    ai_pair: tuple | None = None
    delta: str = ""
    style: rt.Layout = rt.DEFAULT
    progress: float | None = None
    standby: bool = False
    pointer: tuple | None = None
    soft: tuple = ()  # True only for rows continued within the same paragraph.
    preview_dial: tuple | None = None

def _read_state(path):
    raw=path.read_bytes()
    try:
        data=json.loads(raw.decode("utf-8-sig"))
    except (ValueError,RecursionError):
        return raw,None
    if (not isinstance(data,dict) or not data or
            not isinstance(data.get("_preferences",{}),dict) or
            not isinstance(data.get("_chapter_modes",{}),dict) or
            not isinstance(data.get("_last_book"),(str,type(None))) or
            not isinstance(data.get("_shelf",[]),list) or
            not all(isinstance(item,str) for item in data.get("_shelf",[]))):
        return raw,None
    prefs=data.get("_preferences",{})
    keys=prefs.get("hotkeys_v2",[])
    if (not isinstance(keys,list) or not all(isinstance(k,str) for k in keys)
            or not isinstance(prefs.get("layout",{}),dict)
            or not isinstance(prefs.get("desktop_layout",{}),dict)
            or not any(k in ("_preferences","_shelf","_last_book","_chapter_modes")
                       or isinstance(v,dict) for k,v in data.items())):
        return raw,None
    return raw,data


def _replace_state(path,raw):
    tmp=STATE.with_suffix(".tmp") if path==STATE else path.with_name(path.name+".tmp")
    tmp.write_bytes(raw)
    tmp.replace(path)


def load_state(report=lambda message:None):
    backup=STATE.with_suffix(".bak")
    try:
        raw,data=_read_state(STATE)
    except FileNotFoundError:
        raw=data=None
    except OSError:
        report("主文件暂时无法读取")
        raw=data=None
    if data is not None:
        # Seed existing installations and finish a mirror interrupted after commit.
        try:
            if not backup.exists() or backup.read_bytes()!=raw:
                _replace_state(backup,raw)
        except OSError:
            report("主文件正常，备份更新失败")
        return data

    damaged=raw is not None
    for path in (backup,STATE.with_suffix(".tmp")):
        try:
            saved,good=_read_state(path)
        except FileNotFoundError:
            continue
        except OSError:
            damaged=True
            continue
        if good is None:
            damaged=True
            continue
        try:
            if raw is not None:
                _replace_state(STATE.with_suffix(".corrupt"),raw)
            if path==backup:
                _replace_state(STATE,saved)
            else:
                # Preserve the sole remaining valid temporary file until commit.
                path.replace(STATE)
                _replace_state(backup,saved)
        except OSError:
            report("已载入备用配置，磁盘修复未完成")
        else:
            report("已从本地备份恢复" if path==backup else "已从临时文件恢复")
        return good
    if damaged:
        try:
            if raw is not None:
                _replace_state(STATE.with_suffix(".corrupt"),raw)
        except OSError:
            report("无有效备份，损坏文件留存失败")
        else:
            report("无有效备份，已采用默认设置")
    return {}


def write_state(state):
    raw=json.dumps(state,ensure_ascii=False).encode("utf-8")
    _replace_state(STATE,raw)
    # Backup failure must not roll back a committed bookshelf transaction.
    if state:
        try:
            _replace_state(STATE.with_suffix(".bak"),raw)
        except OSError:
            return False
    return True


def encoding_label(codec):
    if not isinstance(codec,str):
        return "自动编码"
    return {"gb18030":"GB18030","utf-16":"UTF-16","utf-8-sig":"UTF-8"}.get(codec,"自动编码")


def prepare_book(path,signature,encoding):
    if path.suffix.lower()==".epub":
        text=book_cache.epub(BOOK_CACHE,path,signature)
        encoding="utf-8"
    else:
        text=path
        encoding=encoding or encoding_for(path)
    with text.open(encoding=encoding) as source:
        source.read(1024)
    return text,encoding,text.stat().st_size


class TrayRoot(tk.Tk):
    """Tcl handles timers and native messages until the first Tk window."""
    def __init__(self):
        super().__init__(useTk=False)
        self.on_ready = None

    def loadtk(self):
        if not self._tkloaded:
            super().loadtk()
            self.withdraw()
            if self.on_ready:
                self.on_ready()

    def state(self, newstate=None):
        if not self._tkloaded and newstate is None:
            return "withdrawn"
        return super().state(newstate)

    def grab_current(self):
        return super().grab_current() if self._tkloaded else None

    def focus_set(self):
        if self._tkloaded:
            super().focus_set()

    def destroy(self):
        self.quit()
        if self._tkloaded:
            super().destroy()
        else:
            tk.Misc.destroy(self)

    def mainloop(self, n=0):
        # A normal Tk mainloop exits immediately with no toplevels.
        super().mainloop(-1)


class Reader:
    edge = "关闭"
    edge_mouse = pointer_panel = None
    progress_value=None
    standby=False
    manual_off=False
    lock_off=False
    parked=False
    applied_light=None
    light_job=None
    def __init__(self, root):
        self.root = root
        self._ui = None
        self.connection = ("pending","")
        self.save_job = self.status_job = None
        self.dirty_since = None
        self.cached_lines = None
        self.page_deferred = False
        self.path = None
        self.encoding = None
        self.signature = None
        self.history = [0]
        self.legacy_history = []
        self.forward_offsets = []
        self.layout_size = 32
        self.page_number = 1
        self.frame = None
        self.image = None
        self.preview_dial = None
        self.preview_last = 0.
        self.setting_notice = False
        self.fullscreen = False
        self.music = False
        self.video = None
        self.video_failed = False
        self.retry_video_at = 0.
        self.reset_requested = False
        self.turn = None
        self.spin_origin = None
        self.music_active = False
        self.static_key = None
        self.dashboard = False
        self.resume_job = None
        self.retries = 0
        self.absent_since = None
        self.encoder_fallback = False
        self.loop_failed = False
        self.pressure_due = 0.
        self.pressure_meter = None
        self.economical = False
        self.watch = Watch()
        self.watch_job = None
        self.monitor_pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix="Status")
        self.alert = ""
        self.preview_due = 0
        self.player = sd_theme.Player()
        self.player.adaptive_sd = True
        self.probe_due = 0.
        self.full_player = FullscreenTheme(APP_DIR, self.player, encode_live_frame, encode_overlay)
        self.defer_catalog = isinstance(root,TrayRoot)
        self.local_themes = {} if self.defer_catalog else catalog(APP_DIR)
        self.card_catalog = sd_library.Catalog(APP_DIR)
        self.player.on_install = self.record_card_install
        self.card_inventory = None
        self.card_epoch = 0
        self.card_message = ""
        self.card_themes = ()
        self.card_job = None
        self.lines = []
        self.sensors = None
        self.dial_shown = None
        self.refresh_interval = 167
        self.reconnect_job = None
        self.chapter_loading = False
        self.chapter_key = None
        self.chapter_mode = "auto"
        self.chapter_rule = "chapter"
        self.chapter_cancel = threading.Event()
        self.chapter_by_number = {}
        self.chapter_by_title = {}
        self.hotkey_error = ""
        self.hotkey_retry = None
        self.took_screen = False
        self.closing = False
        self.thumb = None
        self.autosend = False
        self.pending = None
        self.future = None
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.health=Health(STATE.with_name("reader-health.log"),transfers)
        if getattr(sys,"frozen",False):
            self.health.install()
        self.state = load_state(self.health.config_event)
        preferences = self.state.get("_preferences", {})
        if not isinstance(preferences, dict):
            preferences = {}
        if preferences.get("mouse_edge") in ("下边缘","上边缘","左边缘","右边缘"):
            self.edge = preferences["mouse_edge"]
        self.full_player.lyrics.configure(preferences)
        self.music_info = None
        self.style = rt.Layout.load(preferences.get("layout"))
        self.preview_visible = preferences.get("preview_visible") is not False
        self.preview_pinned = preferences.get("preview_pinned") is True
        layout = preferences.get("desktop_layout")
        self.desktop_layout = dict(layout) if isinstance(layout,dict) else {}
        mode=preferences.get("progress_mode")
        if mode not in ("整书","章节","隐藏"):
            mode="隐藏" if preferences.get("chapter_bar") is False else "章节"
        self.progress_mode=tk.StringVar(root,value=mode)
        def saved_level(key):
            value = preferences.get(key)
            return value if type(value) is int and 1 <= value <= 100 else 100
        self.reading_light = saved_level("reading_brightness")
        self.full_light = saved_level("full_brightness")
        self.lock_off = preferences.get("lock_off") is True
        self.exit_off = preferences.get("exit_off") is not False
        self.lock_animation=tk.BooleanVar(root,value=preferences.get("lock_animation") is not False)
        self.movies=media_import.catalog(APP_DIR)
        self.movie_choice=next(iter(self.movies),"")
        self.import_job=None
        self.copying=False
        self.import_message=""
        self.import_stop=threading.Event()
        scene=preferences.get("lock_scene")
        self.lock_scene=tk.StringVar(root,value=scene if isinstance(scene,str) and
                                     (scene=="魅蓝" or scene in self.movies) else "海洋馆")
        self.skips = self.bounds = ()
        self.total_bytes=0
        self.screen_mode = preferences.get("screen_mode")
        if self.screen_mode not in ("reading","fullscreen","music","ai"):
            self.screen_mode = "fullscreen"
        self.before_music = preferences.get("before_music") == "reading"
        self.delta = tk.StringVar(root,value=preferences.get("delta") if preferences.get("delta") in
                                  ("qsv","nvenc","x264") else "")
        backend = preferences.get("encoder")
        self.encoder_choice = tk.StringVar(root,value=backend if backend in ("qsv","nvenc","x264","loop-qsv","loop-nvenc") else "loop")
        self.backend = self.encoder_choice.get()
        saved_keys = preferences.get("hotkeys_v2", hotkeys.DEFAULTS)
        try:
            self.hotkey_pair = tuple(saved_keys)
            self.parse_hotkeys(self.hotkey_pair)
        except (TypeError, ValueError):
            self.hotkey_pair = hotkeys.DEFAULTS

        self.text_encoding = tk.StringVar(root,value="自动编码")
        saved_size = preferences.get("font_size")
        self.layout_size = saved_size if type(saved_size) is int and saved_size in FONT_SIZES else 32
        self.size = tk.StringVar(root,value=str(self.layout_size))
        saved_step = preferences.get("scroll_step")
        if type(saved_step) is int and saved_step == 1:
            saved_step = SCROLL_STEPS[0]
        step_value = saved_step if type(saved_step) is int and saved_step in SCROLL_STEPS else DEFAULT_STEP
        self.scroll_step = tk.StringVar(root,value=str(step_value))
        saved_palette = preferences.get("palette")
        self.palette = tk.StringVar(root,value=saved_palette if isinstance(saved_palette, str) and saved_palette in PALETTES else "羊皮纸")
        side=preferences.get("side")
        self.side=tk.StringVar(root,value=side if side in ("左侧","右侧") else "右侧")
        self.flip = tk.BooleanVar(root,value=preferences.get("reading_flip") is not False)
        theme = preferences.get("full_theme")
        if (self.defer_catalog and isinstance(theme,str) and theme not in
                (DEFAULT_THEME,LOOP_THEME,OCEAN_THEME) and not theme.startswith(CARD_PREFIX) and theme not in self.movies):
            self.local_themes = catalog(APP_DIR)
            self.defer_catalog = False
        if not isinstance(theme, str) or (theme not in self.local_themes and theme not in self.movies and theme not in (LOOP_THEME,OCEAN_THEME) and not theme.startswith(CARD_PREFIX)):
            theme = DEFAULT_THEME
        if theme==OCEAN_THEME and not ocean_clip(preferences.get("theme_flip") is not False):
            theme=DEFAULT_THEME
        if theme in self.movies:
            self.movie_choice=theme
        elif self.lock_scene.get() in self.movies:
            self.movie_choice=self.lock_scene.get()
        self.full_theme = tk.StringVar(root,value=theme)
        self.theme_flip = tk.BooleanVar(root,value=preferences.get("theme_flip") is not False)
        self.chapter_text = tk.StringVar(root)
        self.chapter_note = tk.StringVar(root,value="输入章号或选择章节")
        self.note = tk.StringVar(root,value="请选择要显示的模式")
        self.update_theme_choices()
        self.refresh_job=root.after(160, self.refresh_theme)
        legacy = preferences.get("lyrics") is not False
        self.reading_lyrics = tk.BooleanVar(root,value=preferences.get("reading_lyrics", legacy) is True)
        self.fullscreen_lyrics = tk.BooleanVar(root,value=preferences.get("fullscreen_lyrics", legacy) is True)
        self.reading_ai = tk.BooleanVar(root,value=preferences.get("reading_ai") is True and not self.reading_lyrics.get())
        self.fullscreen_ai = tk.BooleanVar(root,value=preferences.get("fullscreen_ai") is True and not self.fullscreen_lyrics.get())
        self.alerts = tk.BooleanVar(root,value=preferences.get("ai_alerts") is True)
        if root.state() != "withdrawn":
            self.ensure_ui()
        self.schedule_status()
        self.desktop = DesktopControls(root, self.show_window, self.close, self.desktop_key,
                                       enable_remote=remote_enabled(APP_DIR))
        self.tray_search = None
        self.book_jobs=[]
        self.desktop.on_drop = self.drop_books
        self.desktop.on_chapter = self.open_chapter
        self.desktop.on_mode = self.tray_mode
        self.desktop.on_resume = self.schedule_resume
        self.desktop.on_panel = self.panel_changed
        self.desktop.on_session = self.session_changed
        self.desktop.on_power = self.toggle_power
        self.standby=(self.lock_off or self.lock_animation.get()) and self.desktop.session_locked is True
        self.desktop.screen_off = self.screen_off
        if self.standby:
            self.schedule_status()
        if isinstance(root,TrayRoot):
            root.on_ready = self.bind_window
        else:
            self.bind_window()
        self.auto_updates = preferences.get("auto_updates") is True
        self.update_job = self.update_timer = None
        checked=preferences.get("last_checked")
        self.last_checked=checked if type(checked) is int else 0
        self.pending_install = None
        if self.auto_updates and getattr(sys,"frozen",False):
            self.update_timer=root.after(45000,self.daily_update)
        self.sync_chapter_key()
        self.cleanup_job = root.after(8000, self.prune_cache)
        self.start_hotkeys()
        if self.edge!="关闭":
            self.configure_edge(self.edge,save=False)

    def configure_edge(self,edge,save=True):
        from edge_mouse import EDGES, OFF, EdgeMouse
        if self.edge_mouse:
            self.edge_mouse.stop()
        self.edge = edge if edge in EDGES else OFF
        self.edge_mouse = None if self.edge==OFF else EdgeMouse(self)
        if save:
            self.save_settings()
            if self._ui:
                self._ui.invalidate()

    def bind_window(self):
        root = self.root
        try:
            root.iconbitmap(default=reader_icon())
        except tk.TclError:
            pass
        root.protocol("WM_DELETE_WINDOW", self.minimize_to_background)
        root.bind("<Map>", self.window_visibility, add="+")
        root.bind("<Unmap>", self.window_visibility, add="+")
        for key in ("<Left>", "<Prior>", "<Shift-space>"):
            root.bind(key, self.key_previous)
        for key in ("<Right>", "<Next>", "<space>"):
            root.bind(key, self.key_next)
        root.bind("<Control-g>", self.focus_chapter)
        root.bind("<Home>", lambda e:self.first() if self.reading_keys() else None)
        root.bind("<Control-o>",self.open_dialog)

    def update_menu(self):
        import reader_update
        reader_update.menu(self)

    def daily_update(self):
        if self.update_timer is not None:
            self.root.after_cancel(self.update_timer)
            self.update_timer=None
        if self.auto_updates and not self.closing:
            import reader_update
            reader_update.check(self, automatic=True)
            self.update_timer=self.root.after(3600000,self.daily_update)

    def ensure_ui(self):
        if self._ui is None:
            self.root.loadtk()
            if self.defer_catalog:
                self.local_themes = catalog(APP_DIR)
                self.defer_catalog = False
                self.update_theme_choices()
            from desktop_ui import Desktop
            self._ui = Desktop(self, DEFAULT_THEME, PALETTES, FONT_SIZES, SCROLL_STEPS)
            self._ui.connected(*self.connection)
        return self._ui

    @property
    def ui(self):
        return self.ensure_ui()

    def tray_mode(self, mode):
        if self.root.grab_current() is not None:
            return
        if mode=="reading" and not self.path:
            self.show_window()
            self.open_dialog()
            return
        self.select_screen_mode(mode!="reading", music=mode=="music", dashboard=mode=="ai")

    def connection_changed(self, state, message=""):
        self.connection = (state,message)
        if self._ui is not None:
            self._ui.connected(state,message)

    def change_delta(self):
        self.save_settings()
        if self.autosend and not (self.music or self.dashboard):
            self.retry_sd()

    def show_sd_loop(self):
        self.full_theme.set(LOOP_THEME)
        self.select_full_theme()

    def standby_source(self):
        if self.lock_scene.get().startswith(media_import.PREFIX):
            movie=self.movies.get(self.lock_scene.get())
            if movie and movie.asset(self.theme_flip.get()).is_file():
                return "loop",movie.asset(self.theme_flip.get())
        return "loop",ocean_clip(self.theme_flip.get()) if self.lock_scene.get()=="海洋馆" else None

    @property
    def screen_off(self):
        return self.manual_off or (self.standby and self.lock_off)

    def brightness(self):
        return self.reading_light if self.screen_mode == "reading" else self.full_light

    def change_light(self, value):
        value = min(100, max(1, int(value)))
        if self.brightness() == value:
            return
        if self.screen_mode == "reading":
            self.reading_light = value
        else:
            self.full_light = value
        self.setting_notice=True
        self.schedule_save()
        # Coalesce slider movements without stalling long drags or the USB stream.
        if self.light_job is None and not self.screen_off:
            self.light_job = self.root.after(70, self.flush_light)

    def flush_light(self):
        self.light_job = None
        if not self.closing and not self.screen_off and self.autosend and self.frame:
            self.queue_frame()

    def set_lock_policy(self, action):
        self.lock_off = action == "直接息屏"
        self.lock_animation.set(not self.lock_off)
        self.toggle_standby()

    def set_exit_policy(self, action):
        self.exit_off = action == "直接息屏"
        self.save_settings()
        if self._ui is not None:
            self._ui.invalidate()

    def toggle_power(self):
        if self.closing or self.standby:
            return
        if self.edge_mouse:
            self.edge_mouse.leave(restore=False)
        self.manual_off = not self.manual_off
        self.pending = self.image = self.thumb = None
        self.preview_due = 0
        if self._ui is not None:
            self._ui.preview()
            self._ui.invalidate()
        self.restart_output()

    def restart_output(self):
        self.desktop.screen_off = self.screen_off
        self.schedule_status()
        self.start_hotkeys()
        self.sync_chapter_key()
        if self.refresh_job is not None:
            self.root.after_cancel(self.refresh_job)
        self.refresh_interval = 125
        self.refresh_job = None if self.screen_off else self.root.after(125,self.refresh_theme)
        if self.autosend:
            self.compose()
        elif not self.resume_job and not self.reconnect_job:
            self.retry_sd()

    def toggle_standby(self):
        self.session_changed(self.desktop.session_locked is True)
        self.save_settings()
        if self._ui is not None:
            self._ui.invalidate()

    def session_changed(self,locked):
        standby=locked and (self.lock_animation.get() or self.lock_off)
        if locked and self.edge_mouse:
            self.edge_mouse.leave(warp=False,restore=not standby)
        if self.closing or self.standby==standby:
            return
        self.standby=standby
        self.pending=None
        if standby:
            self.thumb = self.image = None
            if self._ui is not None:
                # Preserve an in-progress chapter search through lock/unlock.
                if self._ui.chapter.visible:
                    self._ui.preview()
                else:
                    self._ui.release()
        elif self._ui is not None:
            self.preview_due = 0
            self._ui.invalidate()
        self.restart_output()
        if standby and self.save_job is not None:
            self.save_progress()

    def panel_changed(self,arrived):
        if not arrived and getattr(self,"health",None):
            self.health.lost("系统报告设备移除")
        if getattr(self,"card_inventory",None) is not None or getattr(self,"card_job",None) is not None:
            self.card_epoch += 1
            self.card_inventory = None
            self.card_message = "设备连接已变化，请重新读取 SD 卡。"
            self.card_themes = ()
            self.update_theme_choices()
        if self.closing or not (self.autosend or self.reconnect_job or self.resume_job):
            return
        if self.reconnect_job is not None:
            self.root.after_cancel(self.reconnect_job)
            self.reconnect_job=None
        if self.resume_job is not None:
            self.root.after_cancel(self.resume_job)
        if arrived:
            self.retries=0
            self.absent_since=None
        self.resume_job=self.root.after(280 if arrived else 650,self.resume_display)

    def change_encoder(self):
        self.backend = self.encoder_choice.get()
        self.video_failed = False
        self.encoder_fallback = self.loop_failed = False
        self.save_settings()
        if self.music:
            self.compose()

    def schedule_resume(self):
        if self.closing or not (self.autosend or self.reconnect_job or self.resume_job):
            return
        if self.resume_job is not None:
            self.root.after_cancel(self.resume_job)
        if self.reconnect_job is not None:
            self.root.after_cancel(self.reconnect_job)
            self.reconnect_job=None
        self.retries=0
        self.resume_job = self.root.after(1100,self.resume_display)

    def resume_display(self):
        self.resume_job = None
        if not self.closing:
            self.retry_sd()

    def toggle_alerts(self):
        self.alert = ""
        self.watch = Watch()
        self.schedule_status()
        self.save_settings()
        self.compose()

    def show_status(self):
        messagebox.showinfo("AI · 最近可见记录", (self.watch.summary if self.alerts.get() or self.dashboard or self.ai_visible()
            else "任务状态提醒已关闭") + "\n\n仅显示本机最近记录，未接入的任务不会显示。")

    def schedule_status(self):
        if not hasattr(self,"status_job"):
            return
        if self.status_job is not None:
            self.root.after_cancel(self.status_job)
            self.status_job = None
        if not self.standby and not self.screen_off and (self.dashboard or self.alerts.get() or self.ai_visible()):
            self.status_job = self.root.after(300, self.check_status)
        elif self.watch_job is not None:
            self.watch_job.cancel()
            self.watch_job = None

    def check_status(self):
        self.status_job = None
        if self.closing:
            return
        if self.watch_job is not None and self.watch_job.done():
            job, self.watch_job = self.watch_job, None
            if self.alerts.get() and job.exception() is None and job.result() is self.watch:
                notice = self.watch.message if time.monotonic() < self.watch.end else ""
                if notice and notice != self.alert:
                    self.desktop.show_notice(notice)
                self.alert = notice
        if (self.dashboard or self.alerts.get() or self.ai_visible()) and self.watch_job is None:
            self.watch_job = self.monitor_pool.submit(self.scan_watch, self.watch)
        self.status_job = self.root.after(5000 if self.economical else 2000, self.check_status)

    @staticmethod
    def scan_watch(watch):
        watch.scan()
        return watch

    def drop_books(self,files):
        if self.closing or self.root.grab_current() is not None or not files:
            return
        # Reuse the background worker. Never change the displayed book on drop.
        job=self.monitor_pool.submit(bookshelf.import_copies,BOOK_CACHE,tuple(files))
        self.book_jobs.append((job,len(files)))
        if len(self.book_jobs)==1:
            self.ui.import_notice("导入中…")
            self.root.after(50,self.finish_drop)

    def finish_drop(self):
        if self.closing:
            return
        job,count=self.book_jobs[0]
        if not job.done():
            self.root.after(60,self.finish_drop)
            return
        self.book_jobs.pop(0)
        try:
            paths=job.result()
            if not paths:
                raise ValueError("请拖入有效的 TXT 或 EPUB 文件，文件夹和空文件无法导入。")
            self.add_books(paths,count)
        except (OSError,ValueError,RuntimeError) as exc:
            self.ui.import_notice("")
            messagebox.showwarning("导入失败",str(exc),parent=self.root)
        if self.book_jobs and not self.closing:
            self.root.after(50,self.finish_drop)

    def add_books(self,paths,count):
        current=bookshelf.shelves(self.state)
        known={Path(p) for p in current}
        added=[str(p) for p in paths if p not in known]
        if added:
            self.commit_shelf(dict(self.state,_shelf=added+current))
        self.ui.shelf_page=0
        if self.ui.view=="shelf":
            self.ui.shelf_message=f"新增 {len(added)} 本 · 已有 {len(paths)-len(added)} 本 · 重复或无效 {count-len(paths)} 项"
        notice=f"新增 {len(added)} 本" if added else "已在书架"
        if count>len(paths):
            notice=f"新增 {len(added)} / {count} 本"
        self.ui.import_notice(notice)

    def open_dialog(self, _event=None):
        self.root.loadtk()
        filename = filedialog.askopenfilename(filetypes=[("小说", "*.txt *.epub"), ("EPUB 电子书","*.epub"), ("TXT 小说", "*.txt")])
        if filename:
            try:
                self.ui.open_shelf_book(bookshelf.library_copy(BOOK_CACHE,filename))
            except (OSError, ValueError, RuntimeError) as exc:
                messagebox.showerror("无法打开小说", str(exc))

    def refresh_theme(self):
        if self.closing or self.screen_off is True:
            self.refresh_job = None
            return
        if self.autosend:
            if (self.refresh_interval >= 5000 and self.frame and self.frame.source
                    and self.frame.source[0] == "loop"):
                # Selection, rotation, resume and session changes compose immediately.
                # A heartbeat needs no page, preview, file lookup or AI snapshot.
                if self.future is None:
                    self.queue_frame()
            else:
                self.compose(periodic=True)
        self.refresh_job=self.root.after(self.refresh_interval if self.autosend else 650, self.refresh_theme)

    def export_page(self):
        if self.fullscreen and not self.music and not self.dashboard and (self.theme_source() or ("",))[0] in ("sd","loop"):
            self.note.set("小屏独立播放时无法导出预览。")
            return
        if not self.preview_allowed():
            self.note.set("请先展开预览并将画面滚回窗口。")
            return
        if self.image is None:
            self.compose()
        if self.image is None:
            self.note.set("请先开启显示，再导出当前画面。")
            return
        destination = filedialog.asksaveasfilename(defaultextension=".jpg", filetypes=[("JPG 图片", "*.jpg")],
                                                   initialfile=f"page-{self.page_number:04d}.jpg")
        if destination:
            try:
                wire_image(self.image, self.output_flip()).save(destination, "JPEG", quality=96,
                                                            subsampling=0, optimize=True)
                self.note.set("已导出 JPG。可在 TURZX 设备管理中上传到 SD 卡。")
                self.ui.saved("预览图片已保存")
            except OSError as exc:
                self.note.set(f"导出失败：{exc}")

    def encoding_changed(self, _event=None):
        if self.path:
            try:
                self.open_book(self.path, start_display=False)
            except (ValueError,OSError) as exc:
                self.text_encoding.set("自动编码")
                self.open_book(self.path,start_display=False)
                messagebox.showwarning("无法使用此编码",str(exc))

    def commit_shelf(self,updated):
        # A failed replace must leave the live book, index and hotkeys untouched.
        if write_state(updated) is False:
            self.health.config_event("书架已保存，备份更新失败")
        self.state=updated
        bookshelf.thumbnail.cache_clear()
        if self._ui is not None:
            self._ui.invalidate()

    def remove_book(self,path):
        current=self.path==path
        updated=bookshelf.revised(self.state,path)
        if current and self.screen_mode=="reading":
            prefs=updated.get("_preferences")
            updated["_preferences"]=dict(prefs if isinstance(prefs,dict) else {},screen_mode="fullscreen")
        self.commit_shelf(updated)
        if not current:
            return
        self.chapter_cancel.set()
        self.chapter_key=None
        self.chapter_loading=False
        self.chapter_by_number.clear()
        self.chapter_by_title.clear()
        self.chapter_text.set("")
        self.chapter_note.set("输入章号或选择章节")
        self.chapter_mode,self.chapter_rule="auto","chapter"
        self.skips=self.bounds=()
        self.path=self.encoding=self.signature=None
        self.progress_value=None
        self.text_path=None
        self.total_bytes=0
        self.text_encoding.set("自动编码")
        self.page_deferred=False
        self.cached_lines=None
        self.history,self.legacy_history,self.forward_offsets=[0],[],[]
        self.lines=[]
        self.page_number=1
        self.before_music=False
        if self.tray_search:
            self.tray_search.cancel()
        if self.screen_mode=="reading":
            self.image=self.thumb=None
            self.select_screen_mode(True)
        else:
            self.start_hotkeys()

    def relocate_book(self,old,new):
        new=new.resolve(strict=True)
        if not new.is_file() or not new.stat().st_size:
            raise ValueError("请选择非空的书籍文件。")
        if old.is_file() and old!=new:
            raise ValueError("原文件已恢复，请直接打开原书。")
        entry=self.state.get(str(old))
        entry=dict(entry) if isinstance(entry,dict) else {}
        bookshelf.revised(self.state,old,new,entry)  # Reject collisions before copying.
        info=new.stat()
        signature=[info.st_size,info.st_mtime_ns]
        changed=entry.get("signature")!=signature
        if changed:
            if not messagebox.askyesno("文件与原记录不一致",
                    f"原书：{old.name}\n所选文件：{new}\n\n文件大小或修改时间不同，可能是另一个版本。"
                    "继续后会按正文长度换算进度和翻页历史，位置可能有偏差。\n\n确认使用这个文件吗？",
                    default="no",icon="warning",parent=self.root):
                return False
            if self.closing:
                return False
            # Windows dialogs run a nested event loop. Use the latest live entry.
            entry=self.state.get(str(old))
            entry=dict(entry) if isinstance(entry,dict) else {}
        new=bookshelf.library_copy(BOOK_CACHE,new)
        updated=bookshelf.revised(self.state,old,new,entry)
        info=new.stat()
        signature=[info.st_size,info.st_mtime_ns]
        codec=entry.get("encoding")
        if codec not in ("utf-8-sig","utf-16","gb18030","utf-8"):
            codec=None
        try:
            data=prepare_book(new,signature,codec)
            if changed:
                bookshelf.remap_history(entry,*data)
        except UnicodeError:
            if not changed or new.suffix.lower()!=".txt":
                raise
            data=prepare_book(new,signature,None)
            bookshelf.remap_history(entry,*data)
        text,encoding,total=data
        history=entry.get("line_history") or entry.get("history")
        offset=history[-1] if valid_offsets(history,LINE_HISTORY_LIMIT) else 0
        if offset:
            with text.open(encoding=encoding) as book:
                book.seek(offset)
                if not book.read(1):
                    raise ValueError("无法恢复原有阅读位置，已保留原记录。")
        final=new.stat()
        if signature!=[final.st_size,final.st_mtime_ns]:
            raise ValueError("文件在核对期间发生变化，请重新选择。")
        entry.update(signature=signature,encoding=encoding,text_bytes=total)
        self.commit_shelf(updated)
        if self.path==old or (self.path is None and updated.get("_last_book")==str(new)):
            self.text_encoding.set(encoding_label(encoding))
            self.open_book(new,start_display=False,prepared=(signature,data))
        return True

    def open_book(self, path, start_display=True, *, prepared=None):
        path=path.resolve()
        entry=self.state.get(str(path),{})
        if prepared is None:
            metadata=path.stat()
            signature=[metadata.st_size,metadata.st_mtime_ns]
            choice=self.text_encoding.get()
            if (self.path is None and not start_display and isinstance(entry,dict)
                    and entry.get("signature")==signature and choice=="自动编码"):
                choice=encoding_label(entry.get("encoding"))
                self.text_encoding.set(choice)
            codec={"UTF-8":"utf-8-sig","GB18030":"gb18030","UTF-16":"utf-16"}.get(choice)
            data=prepare_book(path,signature,codec)
        else:
            signature,data=prepared
        self.progress_value=None
        text_path,encoding,self.total_bytes=data
        self.text_path=text_path
        if (not isinstance(entry, dict) or entry.get("signature") != signature
                or entry.get("encoding", encoding) != encoding):
            entry = {}
        restored = entry.get("history", [0])
        if not valid_offsets(restored, LEGACY_HISTORY_LIMIT):
            restored = [0]
        line_history = entry.get("line_history")
        self.path, self.encoding, self.signature = path, encoding, signature
        modes=self.state.get("_chapter_modes")
        mode=modes.get(str(path)) if isinstance(modes,dict) else None
        self.chapter_mode=(mode if isinstance(mode,str) and mode in chapters.RULES else "auto") if path.suffix.lower()==".txt" else "chapter"
        if (entry.get("line_size") == self.layout_size and rt.Layout.load(entry.get("layout"))==self.style
                and valid_offsets(line_history, LINE_HISTORY_LIMIT)
                and line_history[-1] == restored[-1]):
            self.history = line_history
            self.legacy_history = restored[:-1]
            # Pre-switch histories may contain rows previously wrapped with
            # compact marks. Preserve the current cookie and reflow older rows.
            if isinstance(entry.get("layout"),dict) and "enhanced" not in entry["layout"]:
                self.reflow_history()
        else:
            self.history = [restored[-1]]
            self.legacy_history = restored[:-1]
        page_number = entry.get("page", 1)
        self.page_number = page_number if type(page_number) is int and page_number > 0 else 1
        bookshelf.remember(self.state,path)
        if start_display or self.root.state()!="withdrawn" or self.screen_mode=="reading":
            self.start_chapter_scan(path, encoding, tuple(signature))
        else:
            self.chapter_cancel.set()
            self.chapter_key=None
            self.skips = self.bounds = ()
            self.chapter_by_title.clear()
            self.chapter_by_number.clear()
        self.root.focus_set()
        if self._ui is not None:
            self._ui.invalidate()
        self.cached_lines = None
        self.page_deferred = (not start_display and self.root.state()=="withdrawn"
                              and self.screen_mode!="reading")
        if self.page_deferred:
            self.lines = []
            self.forward_offsets = []
        else:
            self.refresh()
        if start_display:
            self.select_screen_mode(False)

    def previous_book(self):
        saved = self.state.get("_last_book")
        if not saved:
            saved = next((book for book in reversed(self.state) if not book.startswith("_")), None)
        path = Path(saved) if isinstance(saved, str) and saved else None
        return path if path and path.is_file() else None

    def set_chapter_mode(self,mode):
        if not self.path or self.path.suffix.lower()!=".txt" or mode not in chapters.RULES:
            return
        if mode==self.chapter_mode:
            return
        modes=self.state.get("_chapter_modes")
        if not isinstance(modes,dict):
            modes=self.state["_chapter_modes"]={}
        if mode=="auto":
            modes.pop(str(self.path),None)
        else:
            modes[str(self.path)]=mode
        self.chapter_mode=mode
        self.start_chapter_scan(self.path,self.encoding,tuple(self.signature))
        self.cached_lines=None
        if not self.page_deferred:
            self.refresh()
        self.save_settings()

    def start_chapter_scan(self, path, encoding, signature):
        clean=self.style.clean
        mode=self.chapter_mode
        key = path, encoding, signature, clean, mode
        if key == self.chapter_key:
            return
        self.chapter_key = key
        self.chapter_rule="chapter" if mode=="auto" else mode
        self.skips = self.bounds = ()
        self.chapter_cancel.set()
        stop = self.chapter_cancel = threading.Event()
        self.chapter_by_number.clear()
        self.chapter_by_title.clear()
        self.chapter_text.set("")
        self.chapter_loading = True
        self.chapter_note.set("正在读取章节…")
        done = queue.SimpleQueue()

        text_path=self.text_path
        def index_book():
            try:
                scanner=partial(chapters.scan,rule=mode)
                result=book_cache.chapter_index(BOOK_CACHE,path,text_path,encoding,signature,stop,
                                                scanner,rule=mode if path.suffix.lower()==".txt" else None)
                rule=chapters.selected_rule(mode,result)
                skips=rt.duplicates(text_path,encoding,result,stop,rule) if clean and not stop.is_set() else ()
                result=(result,skips,rule)
            except Exception as error:
                # Always finish the UI poll, including unexpected parser failures.
                result = error.with_traceback(None)
            done.put(result)

        threading.Thread(target=index_book, daemon=True).start()
        self.root.after(120, self.finish_chapter_scan, stop, done)

    def finish_chapter_scan(self, stop, done):
        if stop.is_set():
            return
        try:
            result = done.get_nowait()
        except queue.Empty:
            self.root.after(120, self.finish_chapter_scan, stop, done)
            return
        if isinstance(result, Exception):
            self.chapter_loading = False
            self.chapter_note.set("章节读取失败，请检查编码")
            return
        self.chapter_loading = False
        old_rule=self.chapter_rule
        result,self.skips,self.chapter_rule=result
        hidden={start for start,_ in self.skips}
        result=[c for c in result if c.offset not in hidden]
        self.bounds=tuple(source_position(c.offset) for c in result)
        if self.skips or (self.style.smart and old_rule!=self.chapter_rule):
            self.cached_lines=None
            for start,end in self.skips:
                if source_position(start)<=source_position(self.history[-1])<source_position(end):
                    self.history=[next((c.offset for c in result if c.offset==end),end)]
                    if source_position(end)>=self.total_bytes:
                        self.history=[result[-1].offset] if result else [0]
            if not self.page_deferred:
                self.refresh()
        elif self.progress_mode.get()=="章节" and self.lines:
            self.update_progress()
            if not self.fullscreen:
                self.compose()
        for chapter in result:
            self.chapter_by_number.setdefault(chapter.number, chapter)
            title = chapter.title
            if title in self.chapter_by_title:
                title = f"{title}（位置 {chapter.offset}）"
            self.chapter_by_title[title] = chapter
        unit="集" if self.chapter_rule=="episode" else chapters.LABELS[self.chapter_rule]
        count=f"{len(result)} {unit}" if result else "未找到匹配章节"
        self.chapter_note.set(count+(f" · 已隐藏 {len(self.skips)} 个重复章节" if self.skips else ""))

    def window_visibility(self, event):
        if event.widget is self.root and not self.closing:
            self.root.after_idle(self.sync_window_visibility)

    def sync_window_visibility(self):
        if self.closing:
            return
        self.sync_chapter_key()
        # Native minimize and Win+D bypass the tray close handler.
        if self._ui is None:
            return
        if self.root.state() in ("withdrawn","iconic"):
            if self._ui.board is not None:
                self._ui.release()
                self.preview_dial = None
                reading_page.cache_clear()
        elif self._ui.board is None:
            self.preview_due = 0
            self._ui.invalidate()

    def sync_chapter_key(self):
        if self.closing:
            return
        hidden = self.root.state() in ("withdrawn", "iconic")
        if not hidden:
            self.desktop.enable_drop()
            if self._ui is None:
                self.ensure_ui()
        if not hidden and self.tray_search:
            self.tray_search.cancel()
        # Respect an existing custom Ctrl+G even if its mode is currently inactive.
        available = hotkeys.parse("Ctrl+G") not in (hotkeys.parse(k) for k in self.hotkey_pair)
        self.desktop.set_chapter_key(hidden and available and not self.standby and not self.manual_off)

    def open_chapter(self):
        if self.closing:
            return
        if self.edge_mouse:
            self.edge_mouse.leave()
        if self.tray_search:
            self.tray_search.focus()
        elif self.root.grab_current() is not None:
            return
        elif self.root.state() not in ("withdrawn", "iconic"):
            self.root.lift()
            self.root.focus_force()
            self.focus_chapter()
        elif not self.path:
            self.open_dialog()
        else:
            self.root.loadtk()
            from desktop_ui import TrayChapter
            if self.chapter_key is None:
                self.start_chapter_scan(self.path, self.encoding, tuple(self.signature))
            self.tray_search = TrayChapter(self)
            self.tray_search.focus()

    def focus_chapter(self, _event=None):
        self.ui.chapters()
        return "break"

    def jump_chapter(self, _event=None):
        choice = self.chapter_text.get().strip()
        chapter = self.chapter_by_title.get(choice) or self.chapter_by_number.get(chapters.requested_number(choice))
        if chapter is None:
            if choice and self.chapter_by_number:
                self.chapter_note.set("没有找到这一章")
            return "break"
        self.history = [chapter.offset]
        self.legacy_history.clear()
        self.page_number = 1
        if self.root.state() not in ("withdrawn", "iconic"):
            self.root.focus_set()
        label=(f"Episode {chapter.number}" if self.chapter_rule=="episode" else
               f"第 {chapter.number} {chapters.LABELS[self.chapter_rule]}")
        self.chapter_note.set("已跳到"+label)
        self.refresh()
        return "break"

    @staticmethod
    def parse_hotkeys(keys):
        if not all(isinstance(k,str) for k in keys):
            raise ValueError("快捷键格式错误")
        codes = tuple(map(hotkeys.parse, keys))
        if len(codes) != 3 or len(set(codes)) != 3:
            raise ValueError("三个快捷键须各不相同。")
        return tuple(zip((hotkeys.PREVIOUS, hotkeys.NEXT, hotkeys.SWITCH), codes))

    def active_hotkeys(self, bindings):
        if self.fullscreen or not self.path:
            return tuple(binding for binding in bindings if binding[0] == hotkeys.SWITCH)
        return bindings

    def cancel_hotkey_retry(self):
        if self.hotkey_retry is not None:
            self.root.after_cancel(self.hotkey_retry)
            self.hotkey_retry = None

    def retry_hotkeys(self):
        self.hotkey_retry = None
        self.start_hotkeys()

    def start_hotkeys(self):
        self.cancel_hotkey_retry()
        if self.closing:
            return
        if self.standby or self.manual_off:
            self.desktop.set_reading(False)
            self.desktop.clear_keys()
            return
        self.desktop.set_reading(bool(self.path and not self.fullscreen))
        bindings = self.parse_hotkeys(self.hotkey_pair)
        active = self.active_hotkeys(bindings)
        if self.desktop.set_keys(active, partial=True):
            self.hotkey_error = ""
            return
        missing_ids = {action for action, _ in active if action not in self.desktop.keys}
        missing = "、".join(name for name, (action, _) in zip(self.hotkey_pair, bindings)
                          if action in missing_ids)
        self.hotkey_error = f"快捷键 {missing} 暂不可用，正在重试。"
        self.note.set(self.hotkey_error)
        self.hotkey_retry = self.root.after(2500, self.retry_hotkeys)

    def desktop_key(self, action, *, remote=False):
        if self.closing or self.standby or self.manual_off:
            return
        grab=self.root.grab_current()
        if grab is not None:
            if action in (hotkeys.PREVIOUS,hotkeys.NEXT) and hasattr(grab,"step_selection"):
                grab.step_selection(-1 if action==hotkeys.PREVIOUS else 1)
            return
        if self._ui is not None and self._ui.chapter.editing() and action in (hotkeys.PREVIOUS,hotkeys.NEXT):
            self.ui.chapter.step(-1 if action==hotkeys.PREVIOUS else 1)
            return
        if action == hotkeys.SWITCH:
            if remote and not self.path and not self.music:
                self.show_window()
                self.open_dialog()
            else:
                self.switch_theme()
        elif not self.fullscreen and self.path:
            if action == hotkeys.PREVIOUS:
                self.previous()
            elif action == hotkeys.NEXT:
                self.next()

    def edit_hotkeys(self):
        from desktop_ui import shortcut_editor
        shortcut_editor(self)

    def commit_keys(self,updated):
        try:
            bindings = self.parse_hotkeys(updated)
        except (TypeError, ValueError) as error:
            return str(error)
        if not self.desktop.set_keys(self.active_hotkeys(bindings)):
            return "新快捷键被占用，请换一个。"
        self.hotkey_pair = updated
        self.cancel_hotkey_retry()
        self.hotkey_error = ""
        self.save_settings()

    def reading_keys(self):
        return not self.screen_off and self.path and not self.fullscreen and not self.ui.view and not self.ui.chapter.editing()

    def key_previous(self, event):
        if self.reading_keys():
            self.previous()
            return "break"

    def key_next(self, event):
        if self.reading_keys():
            self.next()
            return "break"

    def type_sample(self):
        size=self.layout_size
        style=self.style
        first="　　" if style.smart else ""
        text=first+"“快看，船来了！”远山浮在薄雾里，白帆顺着江水缓缓向前。"
        lines=[]
        soft=[]
        pos=0
        while pos<len(text) and len(lines)<3:
            line,pos=break_line(text,pos,size,style)
            lines.append(line)
            soft.append(pos<len(text))
        top=(HEIGHT-(visible_lines(size,style)-1)*style.pitch(size)-size)//2
        count=2 if size+style.pitch(size)<=104 else 1
        y=max(0,top-(116-size-(count-1)*style.pitch(size))//2)
        return reading_page(tuple(lines[:count]),size,self.palette.get(),style,soft=tuple(soft[:count])).crop((0,y,PANE,y+116))

    def change_layout(self,**changes):
        new=rt.Layout.load({**self.style.save(),**changes})
        if new==self.style:
            return
        if self.path:
            self.reflow_history()
        reset_index=new.clean!=self.style.clean
        self.style=new
        self.cached_lines=None
        if self.path and reset_index:
            self.start_chapter_scan(self.path,self.encoding,tuple(self.signature))
        self.settings_changed()
        if self._ui is not None:
            self._ui.invalidate()

    def reflow_history(self):
        anchors = self.legacy_history + self.history[:-1:visible_lines(self.layout_size,self.style)]
        self.legacy_history = anchors[-(LEGACY_HISTORY_LIMIT - 1):]
        self.history = [self.history[-1]]

    def update_progress(self):
        # Source positions refer to the TXT or extracted EPUB, including decoder cookies.
        mode=self.progress_mode.get()
        self.progress_value=None
        if not self.path or self.page_deferred or not self.total_bytes or mode=="隐藏":
            return
        offset=self.history[-1]
        finished=bool(self.lines) and not self.forward_offsets
        if mode=="整书":
            self.progress_value=1.0 if finished else min(1.0,source_position(offset)/self.total_bytes)
        elif self.bounds:
            self.progress_value=rt.chapter_fraction(offset,self.bounds,self.total_bytes,finished)

    def progress_changed(self):
        self.update_progress()
        self.save_settings()
        if not self.fullscreen:
            self.compose()

    def settings_changed(self, _event=None):
        self.root.focus_set()
        size = int(self.size.get())
        if size != self.layout_size:
            # Keep spaced anchors so backward scrolling can re-wrap in the new size.
            self.reflow_history()
            self.layout_size = size
        self.refresh()
        self.save_settings()

    def first(self, _event=None):
        if self.path:
            self.history = [0]
            self.legacy_history.clear()
            self.page_number = 1
            self.refresh()

    def previous(self, _event=None):
        step = int(self.scroll_step.get())
        while len(self.history) <= step and self.legacy_history:
            anchor = self.legacy_history.pop()
            stop = self.history[0]
            if source_position(anchor) >= source_position(stop):
                continue
            try:
                _, offsets = read_lines(getattr(self,"text_path",self.path), self.encoding, anchor, self.layout_size,
                                        3 * visible_lines(FONT_SIZES[0]),self.style,self.skips,self.chapter_rule)
            except (OSError, ValueError):
                break
            preceding = [offset for offset in offsets if source_position(offset) < source_position(stop)]
            self.history[:0] = preceding
        moved = min(step, len(self.history) - 1)
        if moved:
            del self.history[-moved:]
            self.page_number = max(1, self.page_number - 1)
            self.refresh()

    def wheel(self, event):
        if event.delta > 0:
            self.previous()
        else:
            self.next()

    def next(self, _event=None):
        moved = min(int(self.scroll_step.get()), len(self.forward_offsets))
        if moved:
            self.history = (self.history + self.forward_offsets[:moved])[-LINE_HISTORY_LIMIT:]
            self.page_number += 1
            self.refresh()

    def refresh(self):
        self.page_deferred = False
        if not self.path:
            return
        shown = visible_lines(self.layout_size,self.style)
        try:
            # Keep just a short window of reflowed text and seek cookies.
            # Cache hits work in either direction, without retaining page images.
            path = getattr(self,"text_path",self.path)
            info = path.stat()
            key = (path,info.st_size,info.st_mtime_ns,self.encoding,self.layout_size,self.style,self.skips,self.chapter_rule)
            offset = self.history[-1]
            limit = shown + max(SCROLL_STEPS)
            cached = getattr(self,"cached_lines",None)
            i = cached[2].index(offset) if cached and cached[0]==key and offset in cached[2] else -1
            if i<0 or i+limit>len(cached[2]):
                soft = []
                text, positions = read_lines(path,self.encoding,offset,self.layout_size,limit+2*shown,
                                             self.style,self.skips,self.chapter_rule,soft=soft)
                self.cached_lines = (key,text,positions,soft)
                i = 0
            _, text, positions, soft = self.cached_lines
            lines, offsets = text[i:i+limit], positions[i:i+limit]
        except (OSError, ValueError) as exc:
            self.forward_offsets = []
            self.note.set("无法按当前编码读取，请在上方选择 TXT 编码。" if isinstance(exc, UnicodeError)
                          else f"读取页面失败：{exc}")
            return
        if offsets:
            self.history[-1]=offsets[0]
        self.soft = tuple(soft[i:i+shown])
        self.lines = lines[:shown] or ["文件没有正文。"]
        self.forward_offsets = offsets[1:1 + max(0, len(offsets) - shown)]
        self.update_progress()
        self.state[str(self.path)] = {
            "signature": self.signature, "encoding": self.encoding,
            "history": [*self.legacy_history, self.history[-1]], "page": self.page_number,
            "line_history": self.history.copy(), "line_size": self.layout_size,
            "layout":self.style.save(), "text_bytes":self.total_bytes,
            "finished":bool(lines) and not self.forward_offsets,
        }
        self.schedule_save()
        self.last_turn=time.monotonic()
        self.compose()

    def theme_source(self):
        selection = self.full_theme.get()
        if selection==OCEAN_THEME:
            asset=ocean_clip(self.theme_flip.get())
            return ("loop",asset) if asset else None
        if selection.startswith(media_import.PREFIX) and selection in self.movies:
            asset=self.movies[selection].asset(self.theme_flip.get())
            return ("loop",asset) if asset.is_file() else None
        if selection==LOOP_THEME:
            return "loop",None
        if selection.startswith(CARD_PREFIX):
            return "sd", selection[len(CARD_PREFIX):]
        if selection in self.local_themes:
            return "file", self.local_themes[selection]
        return None

    def update_theme_choices(self):
        ocean=(OCEAN_THEME,) if ocean_clip(True) and ocean_clip(False) else ()
        imports=vars(self).get("movies",{})
        choices = (DEFAULT_THEME, LOOP_THEME, *ocean, *imports, *self.local_themes, *self.card_themes)
        selection = self.full_theme.get()
        if selection.startswith(CARD_PREFIX) and selection not in choices:
            choices += (selection,)
        self.theme_names=choices
        if getattr(self,"_ui",None):self._ui.invalidate()

    def output_flip(self):
        return self.theme_flip.get() if self.fullscreen else self.flip.get()

    def apply_theme_flip(self):
        self.save_settings()
        if self.fullscreen:
            self.select_screen_mode(True, music=self.music, dashboard=self.dashboard)

    def select_full_theme(self, _event=None):
        if self.screen_mode=="fullscreen":
            self.save_settings()
        self.image = self.thumb = None
        if self._ui is not None:self._ui.preview()
        self.preview_due = 0
        self.select_screen_mode(True)

    def reload_themes(self):
        self.local_themes = catalog(APP_DIR)
        if self.full_theme.get() != DEFAULT_THEME and self.theme_source() is None:
            self.full_theme.set(DEFAULT_THEME)
            if self.fullscreen:
                self.select_full_theme()
        self.update_theme_choices()
        self.note.set(f"已识别本地全屏主题 {len(self.local_themes)} 个。")

    def save_turn(self):
        if self.card_job is not None:
            return
        turn=self.turn
        if not self.music or not turn or not turn.clip.done or turn.clip.error:
            self.note.set("请先用循环硬解播放音乐，等唱片生成完毕后再保存。")
            return
        self.card_job=self.executor.submit(self.export_turn,turn)
        self.note.set("正在核对 SD 卡并保存唱片…")
        self.root.after(80,self.finish_turn,turn)

    def export_turn(self,turn):
        if self.turn is not turn:
            raise ValueError("歌曲已切换，请重新选择。")
        self.player.suspend()
        name=sd_theme.install_turn(turn.clip)
        self.card_catalog.installed(name,turn.clip.st_size)
        return name

    def finish_turn(self,turn):
        if self.closing:
            return
        if not self.card_job.done():
            self.root.after(80,self.finish_turn,turn)
            return
        job,self.card_job=self.card_job,None
        self.card_inventory=None
        self.card_message=""
        self.refresh_card_view()
        try:
            name=CARD_PREFIX+job.result()
        except (OSError,ValueError) as error:
            messagebox.showwarning("保存唱片失败",str(error))
            return
        if self._ui is not None:self._ui.saved("唱片已保存到 SD 卡")
        if name not in self.card_themes:
            self.card_themes+= (name,)
        self.update_theme_choices()
        if self.music and self.turn is turn:
            self.full_theme.set(name)
            self.select_full_theme()

    def import_media(self):
        if self.import_job is not None or self.copying:
            return
        path = filedialog.askopenfilename(parent=self.root,title="导入视频或图片",
            filetypes=[("视频或图片"," ".join("*"+s for s in sorted(media_import.FORMATS))),
                       ("视频","*.mp4 *.mov *.mkv *.gif *.avi *.webm *.m4v"),
                       ("静态图片","*.jpg *.jpeg *.png *.webp")])
        if path and not self.closing:
            self.start_import(Path(path))

    def start_import(self,path):
        if self.import_job is not None:
            return
        self.import_stop.clear()
        self.import_status = "正在准备…"
        self.import_message = ""
        # Transcoding cannot occupy the USB worker or the sensor executor.
        pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="Import")
        self.import_job=pool.submit(media_import.convert,APP_DIR,path,self.import_stop,
                                    lambda text:setattr(self,"import_status",text))
        pool.shutdown(wait=False)
        self.poll_import()

    def poll_import(self):
        if self.closing:
            return
        if not self.import_job.done():
            if self.import_message!=self.import_status:
                self.import_message=self.import_status
                self.refresh_card_view()
            self.root.after(220,self.poll_import)
            return
        job,self.import_job=self.import_job,None
        try:
            clip=job.result()
            self.movies[clip.label]=clip
            self.movie_choice=clip.label
            self.import_message="已保存到电脑，可直接播放或设为待机。"
            self.update_theme_choices()
        except (OSError,ValueError) as err:
            self.import_message=str(err)
        self.refresh_card_view()

    def use_movie(self,scene=False):
        clip=self.movies.get(self.movie_choice)
        if not clip:
            return
        if not clip.asset(self.theme_flip.get()).is_file():
            self.import_message="本地文件缺失，请重新导入。"
            self.refresh_card_view()
            return
        if scene:
            self.lock_scene.set(clip.label)
            self.set_lock_policy("播放待机动画")
            self.import_message="已设为电脑锁屏动画。"+("退出续播请先写入 SD 卡。" if not self.exit_off else "")
            self.refresh_card_view()
        else:
            self.full_theme.set(clip.label)
            self.select_full_theme()

    def write_movie(self):
        clip=self.movies.get(self.movie_choice)
        if not clip or self.card_job is not None or self.copying or self.standby or self.import_job is not None:
            return
        flip=self.theme_flip.get()
        self.copying=True
        self.pending=None
        self.import_message="正在核对 SD 卡并写入，请保持 USB 连接…"
        self.refresh_card_view()
        self.card_job=self.executor.submit(self.copy_movie,clip,flip,self.card_epoch)
        self.root.after(120,self.finish_movie_copy,clip,flip,self.card_epoch,self.screen_mode)

    def copy_movie(self,clip,flip,epoch):
        if self.card_epoch!=epoch or self.closing or self.standby:
            raise ValueError("连接或会话已变化，请重试。")
        asset=clip.asset(flip)
        try:
            sd_library.capacity()
            name=sd_theme.video_name(asset)
            size=asset.stat().st_size
            existing=sd_theme.remote_size(sd_theme.owned_path(name))
            if existing and existing!=size:
                raise ValueError("卡上同名文件长度异常，已停止写入。")
            if not existing:
                self.stop_audio()
                self.player.suspend()
                if self.card_epoch!=epoch or self.closing or self.standby:
                    raise ValueError("连接或会话已变化，请重试。")
                sd_theme.install(asset,expected=name)
            self.card_catalog.installed(name,size,clip.label+(" · 180°" if flip else " · 正向"))
            self.player.failures.pop(asset,None)
            return name
        finally:
            if self.parked:
                close_session()

    def finish_movie_copy(self,clip,flip,epoch,mode):
        if self.closing:
            return
        if not self.card_job.done():
            self.root.after(120,self.finish_movie_copy,clip,flip,epoch,mode)
            return
        job,self.card_job=self.card_job,None
        self.copying=False
        self.card_inventory=None
        try:
            name=CARD_PREFIX+job.result()
            if self.card_epoch!=epoch:
                raise ValueError("连接已变化，请刷新 SD 卡核对。")
            if name not in self.card_themes:
                self.card_themes+=(name,)
            self.update_theme_choices()
            self.import_message="已核实 SD 卡文件。"
            if (not self.standby and not self.screen_off and self.screen_mode==mode and
                    self.theme_flip.get()==flip and self.movie_choice==clip.label and
                    self._ui is not None and self._ui.view=="movies"):
                self.use_movie()
                return
        except (OSError,ValueError) as err:
            self.import_message="写入失败 · "+str(err)
        if self.autosend:
            self.compose()
        if self._ui is not None and self._ui.view=="library":
            self.read_card_themes()
        self.refresh_card_view()

    def record_card_install(self,name,size):
        key = self.full_player.key
        title = None
        if key and key[0][0]=="file" and name.startswith("reader-theme-"):
            title = key[0][1].stem+(" · 180°" if key[1] else " · 正向")
        self.card_catalog.installed(name,size,title)

    def refresh_card_view(self):
        if self._ui is not None and self._ui.view in ("library","movies"):
            self._ui.invalidate()

    def read_card_themes(self, reuse=False):
        if self.card_job is None:
            self.start_card_work(None,reuse=reuse)

    def play_card_video(self,item):
        if (self.card_job is not None or not self.card_inventory or
                item not in self.card_inventory.files or not item.complete):
            return
        self.full_theme.set(CARD_PREFIX+item.name)
        self.select_full_theme()

    def delete_card_video(self,item):
        card = self.card_inventory
        if (not card or item not in card.files or self.card_job is not None
                or not item.removable or item.name==card.active or self.standby):
            return
        text = (f"从小屏 SD 卡永久删除此视频？\n\n{item.name}\n"
                f"{item.title or sd_library.describe(item.name)}   ·   {sd_library.units(item.size)}\n\n"
                "只删除卡内这一份，无法撤销。电脑上的文件不受影响。"
                "\n内置动画或主题在下次使用时可能会重新写入。")
        if not messagebox.askyesno("删除 SD 卡视频",text,parent=self.root,default="no",icon="warning"):
            return
        if (not self.closing and self.card_inventory is card and self.card_job is None
                and not self.standby and self._ui and self._ui.view=="library"):
            self.start_card_work(item)

    def start_card_work(self,item,*,reuse=False):
        self.card_message = "正在核对并删除…" if item else "正在读取小屏 SD 卡…"
        epoch = self.card_epoch
        extras = tuple(s[len(CARD_PREFIX):] for s in self.theme_names if s.startswith(CARD_PREFIX))
        self.card_job = self.executor.submit(self.card_work,epoch,self.card_inventory,item,extras,reuse)
        self.refresh_card_view()
        self.root.after(70,self.finish_card_themes,epoch,item)

    def card_work(self,epoch,card,item,extras,reuse=False):
        def cancelled():
            return self.closing or self.card_epoch!=epoch or self.standby
        try:
            if item:
                if cancelled():
                    raise ValueError("已取消删除，请刷新。")
                self.stop_video()
                self.card_catalog.remove(card,item,self.player,cancelled)
            if reuse and item is None:
                return self.card_catalog.browse(self.player,extras,epoch)
            return self.card_catalog.scan(self.player,extras,epoch=epoch)
        finally:
            if self.parked:
                close_session()

    def finish_card_themes(self,epoch,item):
        if self.closing:
            return
        if not self.card_job.done():
            self.root.after(70,self.finish_card_themes,epoch,item)
            return
        job, self.card_job = self.card_job, None
        try:
            card = job.result()
            if self.card_epoch!=epoch:
                raise ValueError("设备连接已变化，请刷新核对。")
            if item and card.active=="" and self.screen_mode=="fullscreen" and not self.screen_off:
                selected = self.full_theme.get()
                if selected.startswith(CARD_PREFIX) and selected!=CARD_PREFIX+item.name:
                    from dataclasses import replace
                    card = replace(card,active=selected[len(CARD_PREFIX):])
            self.card_inventory = card
            self.card_themes = tuple(CARD_PREFIX+v.name for v in card.files if v.complete)
            self.card_message = ""
            if item:
                if any(v.name==item.name for v in card.files):
                    self.card_message = "卡内仍有同名文件，请核对。"
                else:
                    self.card_message = "已删除 1 个视频，容量已刷新。"
                    if self.full_theme.get()==CARD_PREFIX+item.name:
                        self.full_theme.set(DEFAULT_THEME)
                        self.save_progress()
        except (OSError,ValueError) as error:
            self.card_inventory = None
            self.card_themes = ()
            self.card_message = ("请刷新核对删除结果 · " if item else "读取失败 · ")+str(error)
        self.update_theme_choices()
        if item and self.autosend and not self.screen_off:
            self.compose()

    def preview_allowed(self):
        if not getattr(self,"_ui",None) or not self.preview_visible or self.root.state() in ("iconic","withdrawn"):
            return False
        return self._ui.preview_in_view()

    def draw_preview(self, image):
        # Only the Tk thread owns the full-size export image and desktop photo.
        if isinstance(image,tuple):
            pane,key=image
            if self.image is None or self.preview_dial!=key:
                self.preview_due=0
                return
            x=MIRROR_WIDTH if key[0]=="右侧" else 0
            self.image.paste(pane,(x,0))
            self.ui.preview(pane,x)
        else:
            self.image=image
            self.preview_dial=image.info.get("reader_dial")
            self.ui.preview()
        self.preview_last=time.monotonic()
        self.preview_due=self.preview_last+(.45 if self.music and not self.economical else 1.0)

    def ai_visible(self):
        if self.music or getattr(self,"dashboard",False):
            return False
        if self.fullscreen and hasattr(self,"full_theme") and (self.full_theme.get() in (LOOP_THEME,OCEAN_THEME) or self.full_theme.get().startswith((CARD_PREFIX,media_import.PREFIX))):
            return False
        flag = getattr(self,"fullscreen_ai" if self.fullscreen else "reading_ai",None)
        return bool(flag and flag.get())

    def adjust_lyrics(self, source, delta):
        lyrics = self.full_player.lyrics
        if lyrics.source() == source:
            lyrics.adjust(source, delta)
            self.setting_notice=True
            self.schedule_save()
            self.preview_due = 0
        if self._ui is not None:
            self._ui.invalidate_controls()

    def lyric_directory(self):
        lyrics = self.full_player.lyrics
        path = filedialog.askdirectory(parent=self.root, title="选择本地 LRC 目录",
                                       initialdir=lyrics.folder or str(Path.home()/"Music"))
        if path:
            lyrics.folder = path
            self.save_settings()
            self._ui.invalidate()

    def toggle_cloud_lyrics(self):
        lyrics = self.full_player.lyrics
        lyrics.cloud_enabled = not lyrics.cloud_enabled
        self.save_settings()
        self._ui.invalidate_controls()

    def align_clock(self):
        from tkinter import simpledialog
        import re
        lyrics = self.full_player.lyrics
        track = lyrics.selected()
        if not track or not track.estimated:
            return
        text = simpledialog.askstring("对齐播放进度", "输入播放器此刻的分:秒，例如 01:25。仅对本曲有效。", parent=self.root)
        if text is None:
            return
        match = re.fullmatch(r"(\d{1,3})[:：]([0-5]?\d)", text.strip())
        if not match or not lyrics.synchronize(track, int(match[1])*60+int(match[2])):
            messagebox.showwarning("未对齐", "请核对当前曲目和分秒，时间需在歌曲时长以内。", parent=self.root)
        self._ui.invalidate_controls()

    def change_header(self, fullscreen, ai_selected):
        words,ai = ((self.fullscreen_lyrics,self.fullscreen_ai) if fullscreen
                    else (self.reading_lyrics,self.reading_ai))
        selected,other = (ai,words) if ai_selected else (words,ai)
        if selected.get():
            other.set(False)
        self.schedule_status()
        self.save_settings()
        if self.fullscreen==fullscreen and not self.music and not self.dashboard:
            self.compose()

    def compose(self, periodic=False):
        if getattr(self,"copying",False) is True:
            return
        if self.screen_off:
            if self.autosend and not self.parked:
                self.frame = ScreenOutput((),True,False,0,("off",None),False)
                self.queue_frame()
            elif self.parked:
                self.connection_changed("online", "小屏已息屏")
                self.note.set("小屏已息屏，点亮屏恢复当前模式。")
            return
        self.parked = False
        if self.standby:
            if self.autosend and not (periodic and self.future is not None):
                self.frame=ScreenOutput((),True,self.theme_flip.get(),0,self.standby_source(),False,standby=True)
                self.queue_frame()
            return
        if not self.fullscreen and not self.path:
            return
        if periodic and self.future is not None:
            return
        now = time.monotonic()
        # Never throttle the display worker or playback clock with desktop work.
        visible=self.preview_allowed()
        # Page turns already sample the instruments and submit the new foreground.
        # A paced H.264 loop has its own clock: avoid a competing background PNG
        # immediately before the next turn, but never skip lyrics or legacy pumps.
        if (periodic and not self.fullscreen and self.refresh_interval==500
                and now-getattr(self,"last_turn",0)<.60 and not self.reading_lyrics.get()
                and not self.reading_ai.get() and not self.edge_mouse
                and isinstance(self.player.stream,sd_theme.PacedStream)
                and (not visible or self.image is not None and self.preview_due)):
            return
        preview=visible and (not periodic or self.image is None or
                            (now>=self.preview_due and not self.economical))
        if preview and not periodic and self.image is not None and not self.economical and now-self.preview_last<.12:
            self.preview_due=0
            preview=False
        soft = getattr(self,"soft",()) if self.lines and not self.fullscreen else ()
        values = (tuple(self.lines), int(self.size.get()), self.palette.get(), self.side.get())
        if self.edge_mouse and self.edge_mouse.point:
            pointer = (*self.edge_mouse.point,self.screen_mode,self.brightness())
            self.frame = ScreenOutput(values,self.fullscreen,self.output_flip(),0,("pointer",None),False,
                                      style=self.style,progress=self.progress_value,pointer=pointer,soft=soft)
            if self.autosend:
                self.queue_frame()
            return
        frame = int(now * theme_panel.FPS)
        source = (self.theme_source() or ("builtin", None)) if self.fullscreen else None
        if getattr(self,"dashboard",False):
            source = ("ai",self.watch.snapshot)
        elif self.music:
            source = ("music", None)
        lyrics = self.fullscreen_lyrics if self.fullscreen else self.reading_lyrics
        ai_pair = self.watch.compact() if self.ai_visible() else None
        style=getattr(self,"style",rt.DEFAULT)
        progress=None if self.fullscreen else self.progress_value
        self.frame = ScreenOutput(values,self.fullscreen,self.output_flip(),frame,source,preview,
                                  bool(lyrics.get() and not ai_pair),ai_pair=ai_pair,delta=self.delta.get(),style=style,progress=progress,soft=soft,
                                  preview_dial=self.preview_dial if preview and self.image is not None else None)
        if self.autosend:
            self.queue_frame()
        elif preview and not self.fullscreen:
            self.draw_preview(render(*values, self.dial_shown, frame,style=style,progress=progress,soft=soft))

    def toggle_output(self):
        if self.autosend:
            self.switch_theme()
        else:
            self.select_screen_mode(self.fullscreen or not self.path, music=self.music, dashboard=self.dashboard)

    def switch_theme(self):
        if self.music or self.dashboard:
            self.select_screen_mode(not (self.before_music and self.path))
            return
        if not self.path and self.fullscreen:
            self.show_window()
            self.open_dialog()
            return
        self.select_screen_mode(not self.fullscreen)

    def select_screen_mode(self, fullscreen, *, music=False, dashboard=False):
        if self.edge_mouse:
            self.edge_mouse.leave(restore=False)
        if not fullscreen and not self.path:
            self.note.set("请先打开 TXT 或 EPUB 文件。")
            return
        if self.reconnect_job is not None:
            self.root.after_cancel(self.reconnect_job)
            self.reconnect_job = None
        if (music or dashboard) and self.screen_mode not in ("music","ai"):
            self.before_music = self.screen_mode == "reading"
        if not fullscreen and self.path and self.chapter_key is None:
            self.start_chapter_scan(self.path,self.encoding,tuple(self.signature))
        self.dashboard = dashboard
        self.music = music
        self.fullscreen = fullscreen
        self.autosend = True
        self.refresh_interval=125
        if getattr(self,"refresh_job",None) is not None:
            self.root.after_cancel(self.refresh_job)
            self.refresh_job=None if self.screen_off else self.root.after(125,self.refresh_theme)
        self.start_hotkeys()
        self.note.set(self.hotkey_error or ("正在切换到全屏主题…" if fullscreen else "正在切换到阅读模式…"))
        mode = "fullscreen" if fullscreen else "reading"
        if dashboard:
            mode = "ai"
            self.note.set("正在读取 Codex 和 agy 的任务状态…")
        elif music:
            mode = "music"
            self.note.set("正在切换到音乐模式…")
        if self.screen_mode != mode:
            if self.screen_mode == "reading":
                rt.release_fonts()
                self.cached_lines=None
            self.preview_due=self.preview_last=0.
            self.preview_dial=self.image=self.thumb=None
            self.music_info=None
            self.screen_mode = mode
            self.save_progress()
        if getattr(self,"_ui",None):self._ui.changed(mode)
        self.schedule_status()
        if fullscreen:
            self.cached_lines = None
        if not fullscreen and getattr(self,"page_deferred",False):
            self.refresh()
        else:
            self.compose()

    def retry_sd(self):
        if self.closing:
            return
        if self.future is not None:
            self.reset_requested = True
            return
        self.parked = False
        self.executor.submit(self.reset_device)
        self.select_screen_mode(self.fullscreen or not self.path, music=self.music, dashboard=self.dashboard)

    def reset_device(self):
        self.pointer_panel = None
        self.applied_light = None
        self.player.retry()
        self.stop_audio()
        self.full_player.reset()
        if self.sensors is not None:
            self.sensors.close()
            self.sensors=None
        self.static_key = None
        close_session()

    def reconnect(self,probe=None):
        # Check Windows enumeration without opening a handle. Device notifications
        # are not guaranteed across sleep or a hub reset. Never block the GUI.
        from turzx_usb import interface_paths
        self.reconnect_job=None
        if self.closing or self.autosend:
            return
        if probe is None:
            probe=self.executor.submit(interface_paths)
        if not probe.done():
            self.reconnect_job=self.root.after(75,self.reconnect,probe)
            return
        if not probe.exception() and len(probe.result())!=1:
            now=time.monotonic()
            if self.absent_since is None:
                self.absent_since=now
            interval=500 if now-self.absent_since<60 else 2000
            self.reconnect_job=self.root.after(interval,self.reconnect)
            return
        if self.absent_since is not None:
            self.retries=0
            self.absent_since=None
        self.retry_sd()

    def stop_video(self):
        if self.video is not None:
            video, self.video = self.video, None
            try:
                video.close()
            except (OSError, ValueError):
                pass

    def stop_turn(self, *, keep=False):
        turn=getattr(self,"turn",None)
        if turn is None:
            return
        if not keep:
            self.turn=None
            turn.close()
        if self.player.stream_asset is turn.clip:
            self.player.suspend()
        self.player.stream_failures.discard(turn.clip)

    def show_turn(self, frame, view, details, codec="x264"):
        from vinyl import Turn,FPS
        data,album=(details[:2] if details else ("",""))
        key=view[1],view[2],album,data,frame.flip
        if self.turn is None or self.turn.key!=key or getattr(self,"turn_codec",codec)!=codec:
            self.stop_turn()
            self.turn_codec=codec
            self.turn=Turn(APP_DIR,key,codec)
        turn=self.turn
        clip=turn.clip
        if clip.error or (not clip.done and time.monotonic()-turn.started>25):
            return None
        if len(clip.frames)<24:
            # Keep the controls responsive while the first frames are prepared.
            image=self.static_display(("prepare",key),lambda:render_music(view,details,frame.notice,rotation=0),frame)
            return Playback("黑胶唱片 · 正在准备循环",image,100)
        self.static_key=None
        def encode():
            image = render_music(view,details,frame.notice,foreground=True)
            return self.full_player.layers.strips.encode(image,frame.flip,encode_overlay)
        overlay=(view[5],progress_pixels(view[3],view[4]),details[2:] if details else (),frame.notice)
        result=self.player.present(clip,overlay,encode,fps=FPS)
        if not result:
            return None
        self.took_screen=True
        preview=None
        if frame.preview:
            preview=render_music(view,details,frame.notice,rotation=self.player.stream.total/FPS)
        return Playback("黑胶唱片 · 循环硬解 · "+codec+" · "+result[0],preview,200 if getattr(self,"economical",False) else 125)

    def stop_audio(self):
        self.stop_video()
        self.stop_turn()
        self.spin_origin=None
        self.video_failed = False
        self.retry_video_at = 0.
        if getattr(self,"music_active",False):
            self.music_active = False
            self.encoder_fallback = self.loop_failed = False
            self.static_key = None
            release_music()
            self.full_player.layers.clear()
            self.full_player.lyrics.disable()
            theme_panel.lyric_mask.cache_clear()
            theme_panel.prefix_width.cache_clear()

    def static_display(self, key, render_image, frame):
        if key == self.static_key and time.monotonic()>=getattr(self,"probe_due",0.):
            from turzx_usb import panel_version
            panel_version()
            self.probe_due=time.monotonic()+15
        if key == self.static_key and not frame.preview:
            return None
        image = render_image()
        if key != self.static_key:
            display_image(encode_live_frame(image,frame.flip))
            self.static_key = key
            self.probe_due=time.monotonic()+15
            self.took_screen = True
        return image if frame.preview else None

    def low_priority_render(self):
        now=time.monotonic()
        if now >= self.pressure_due:
            if self.pressure_meter is None:
                self.pressure_meter = theme_panel.CpuLoad()
            cpu = self.pressure_meter.sample() or 0
            from telemetry import MemoryStatus
            import ctypes
            memory = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
            valid = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory))
            busy = cpu > (66 if self.economical else 80) or (valid and memory.load>=(85 if self.economical else 90))
            if busy:
                self.cooldown=now+12
            self.economical=bool(busy or now<getattr(self,"cooldown",0))
            self.pressure_due = now+2
        return self.economical

    def special_screen(self, frame):
        if self.sensors is not None:
            self.sensors.close()
            self.sensors = None
        if self.full_player.key is not None:
            self.full_player.reset()
        if not self.music_active and self.static_key is None:
            self.full_player.layers.clear()
            reading_page.cache_clear()
            self.player.suspend()
            theme_panel.clear_background()
            theme_panel.label_mask.cache_clear()
            theme_panel.font.cache_clear()
        if frame.source[0]=="ai":
            from ai_panel import render as dashboard
            self.stop_audio()
            self.full_player.lyrics.disable()
            snapshot=frame.source[1]
            from ai_panel import display_key
            key=("ai",frame.flip,display_key(snapshot,time.time()))
            image=self.static_display(key,lambda:dashboard(snapshot),frame)
            return Playback("Codex / agy", image, 2000)

        self.music_active = True
        lyrics=self.full_player.lyrics
        backend=self.backend
        if self.encoder_fallback:
            backend="loop" if backend.startswith("loop-") else "x264"
        if backend in ("qsv","nvenc") and self.video and getattr(self.video,"slow_windows",0)>=2:
            self.encoder_fallback=True
            backend="x264"
        if self.economical and not backend.startswith("loop"):
            backend="loop"
        if getattr(self,"loop_failed",False) and backend.startswith("loop"):
            backend="x264"
        if self.video and (self.video.encoder.flip!=frame.flip or self.video.encoder.backend!=backend):
            self.stop_video()
        view,details=lyrics.music()
        if not backend.startswith("loop"):
            self.stop_turn()
        if view[0]!="playing":
            self.stop_video()
            self.stop_turn(keep=view[0]=="paused")
            self.spin_origin=None
            key=("still",view,details,frame.flip,frame.notice)
            image=self.static_display(key,lambda:render_music(view,details,frame.notice),frame)
            return Playback("黑胶唱片 · "+("已暂停" if view[0]=="paused" else "等待播放"),image,250)
        if backend.startswith("loop"):
            result=self.show_turn(frame,view,details,backend.partition("-")[2] or "x264")
            if result is not None:
                return result
            self.stop_turn()
            if backend!="loop":
                self.encoder_fallback=True
                return self.special_screen(frame)
            self.encoder_fallback=self.loop_failed=True
            backend="x264"
        self.static_key=None
        if self.video_failed and time.monotonic()>=self.retry_video_at:
            self.video_failed=False
        if not self.video_failed:
            try:
                if self.video is None:
                    self.video=live_video.Video(APP_DIR,frame.flip,backend)
                for _ in range(12):
                    self.video.reserve()
                    view,details=lyrics.music()
                    now=time.monotonic()
                    if getattr(self,"spin_origin",None) is None:
                        self.spin_origin=now
                    image=render_music(view,details,frame.notice,economical=self.low_priority_render(),
                                       rotation=now-self.spin_origin)
                    self.video.push(image,reserved=True)
                    self.took_screen=True
                    if self.closing or self.pending is not None or view[0]!="playing":
                        break
                rate=self.video.fps
                label=f"发送 {rate:.1f} FPS" if rate else "启动中"
                if self.encoder_fallback:
                    label+=" · 已回退软件编码"
                return Playback("黑胶唱片 · H.264 · "+backend+" · "+label,image if frame.preview else None,20)
            except DeviceUnavailable:
                self.stop_video()
                raise
            except (OSError,ValueError):
                active=self.video is not None
                self.stop_video()
                if backend in ("qsv","nvenc"):
                    self.encoder_fallback=True
                    return self.special_screen(frame)
                now=time.monotonic()
                if active and (not self.retry_video_at or now-self.retry_video_at>=30):
                    self.retry_video_at=now+3
                else:
                    self.retry_video_at=float("inf")
                self.video_failed=True
        image=render_music(view,details,frame.notice)
        display_image(encode_live_frame(image,frame.flip))
        self.took_screen=True
        label="视频暂停，稍后自动重试" if self.retry_video_at!=float("inf") else "硬解不可用，已回退 PNG"
        return Playback("黑胶唱片 · "+label,image if frame.preview else None,125)

    def send_current_frame(self, frame):
        if frame.source == ("pointer",None):
            from pointer_panel import Panel
            if self.pointer_panel is None:
                self.pointer_panel = Panel()
                self.stop_video()
                self.static_key = self.full_player.last_key = self.full_player.last_digest = None
                # A paced background is already pumping in a separate worker.
                # Standalone SD playback or differential video must be resumed
                # on exit because the firmware drops them on a foreground write.
                if not isinstance(self.player.stream,sd_theme.PacedStream):
                    self.player.suspend()
            self.player.update_overlay(frame,lambda:self.pointer_panel.encode(frame,reading_page))
            self.took_screen = True
            return Playback("鼠标穿屏",interval=500)
        if self.pointer_panel is not None:
            self.pointer_panel = None
            # A standalone USB loop uses this marker to clear the temporary
            # overlay and restart its video. Static modes have no such reset.
            if self.player.stream is None:
                self.player.overlay_key = None
        if frame.source and frame.source[0] in ("sd","loop"):
            if self.full_player.key != (frame.source,frame.flip):
                self.stop_audio()
                self.static_key = None
                self.full_player.lyrics.disable()
                if self.sensors is not None:
                    self.sensors.close()
                    self.sensors = None
                reading_page.cache_clear()
                theme_panel.clear_background()
                theme_panel.font.cache_clear()
                theme_panel.label_mask.cache_clear()
                theme_panel.lyric_mask.cache_clear()
                theme_panel.prefix_width.cache_clear()
            # present() still checks playback, handles SD failures and pumps USB fallback.
            result = self.full_player.present(frame.source,frame.flip,None,0)
            self.took_screen = True
            return result
        self.low_priority_render()
        if frame.source and frame.source[0] in ("music","ai"):
            return self.special_screen(frame)
        self.stop_audio()
        self.static_key=None
        if not frame.lyrics or (frame.source and frame.source[0] != "builtin"):
            self.full_player.lyrics.disable()
        delta=(APP_DIR,frame.delta) if frame.delta and not self.economical else None
        if self.sensors is None:
            self.sensors = Sensors(theme_panel.CpuLoad())
        self.dial_shown = self.sensors.sample(full=frame.fullscreen)
        metrics = self.dial_shown
        if frame.fullscreen:
            if self.full_player.key is None:
                reading_page.cache_clear()
            result = self.full_player.present(frame.source, frame.flip, metrics, frame.animation, frame.preview, frame.lyrics, frame.notice,frame.ai_pair,delta)
            if isinstance(self.sensors,Sensors) and self.sensors.period != self.full_player.period:
                self.sensors.period = self.full_player.period
                self.sensors.due = 0
            if frame.ai_pair:
                result.status += " · AI 状态"
            elif self.full_player.caption:
                result.status += " · "+self.full_player.lyrics.source()+"歌词"
        else:
            if self.full_player.key is not None:
                self.full_player.reset()
                self.full_player.group=None
                if isinstance(self.sensors,Sensors):
                    if self.sensors.zone is not None:
                        self.sensors.zone.close()
                        self.sensors.zone=None
                    self.sensors.full_monitor=None
                theme_panel.clear_background()
            side = frame.values[3]
            asset = sd_theme.native_clip(sd_theme.READ_RIGHT if side == "右侧" else sd_theme.READ_LEFT, frame.flip)
            caption = self.full_player.lyrics.current() if frame.lyrics else frame.ai_pair
            options=dict(style=frame.style,progress=frame.progress,soft=frame.soft)
            book=(*frame.values,frame.style,frame.progress,frame.soft)
            key = book, reading_metrics(metrics, caption), caption, frame.notice

            def overlay():
                def original():
                    return encode_overlay(render(*frame.values, metrics, None, overlay=True,
                                                 lyrics=caption, notice=frame.notice,**options), frame.flip)
                data = self.full_player.layers.encode(metrics, frame.flip, caption, frame.notice,
                                                      original, book, reading_page, static_caption=bool(frame.ai_pair))
                if not frame.preview:
                    reading_page.cache_clear()
                return data

            native = self.player.present(asset, key, overlay, fps=32,delta=delta)
            if native:
                image=None
                if frame.preview:
                    dial=(side,key[1],caption,frame.notice)
                    if frame.preview_dial==dial:
                        image=(reading_page(*book[:3],*book[4:]),dial)
                    else:
                        image=render(*frame.values,metrics,0,lyrics=caption,notice=frame.notice,**options)
                        image.info["reader_dial"]=dial
                result = Playback(native[0], image, native[1])
            else:
                self.player.suspend()
                image = render(*frame.values, metrics, frame.animation, lyrics=caption, notice=frame.notice,**options)
                display_image(encode_png(image, frame.flip))
                result = Playback("电脑本地动画", image if frame.preview else None, 167)
            if frame.ai_pair:
                result.status += " · AI 状态"
            elif caption:
                result.interval = min(result.interval, 125)
                result.status += " · "+self.full_player.lyrics.source()+"歌词"
        self.took_screen = True
        return result

    def queue_frame(self):
        self.pending = self.frame
        if self.future is None:
            self.start_send()
        elif self.future.done():
            self.root.after_cancel(self.send_job)
            self.check_send()
        elif not self.fullscreen:
            self.root.after_cancel(self.send_job)
            self.send_job=self.root.after(5,self.check_send)

    def apply_light(self, level):
        # Only called on the single display executor or after it has stopped.
        if level != self.applied_light:
            set_brightness(level)
            self.applied_light = level

    def park_display(self):
        # Even if the panel was playing a previous session's loop, stop decoding.
        try:
            self.full_player.lyrics.disable()
            self.stop_audio()
            self.player.retry()
            self.full_player.reset()
            self.static_key = None
            if self.sensors is not None:
                self.sensors.close()
                self.sensors = None
            reading_page.cache_clear()
            for cached in (theme_panel.animation,theme_panel.preview_art,theme_panel.label_mask,theme_panel.font,
                           theme_panel.lyric_mask,theme_panel.prefix_width):
                cached.cache_clear()
            self.apply_light(0)
            sd_theme.stop()
            sd_theme.request(123,status=None)
            display_image(blank_frame(255))
            self.took_screen = True
        finally:
            close_session()
        return Playback("小屏已息屏", interval=1000)

    def send_display(self, frame, level):
        if frame.source == ("off",None):
            self.pointer_panel = None
            return self.park_display()
        # Publish the fresh foreground before waking a previously dark panel.
        result = self.send_current_frame(frame)
        self.apply_light(level)
        return result

    def start_send(self):
        frame, self.pending = self.pending, None
        level = self.full_light if frame.fullscreen else self.reading_light
        self.future = self.executor.submit(self.send_display, frame, level)
        self.send_job = self.root.after(10 if self.music else 32, self.check_send)

    def check_send(self):
        if self.closing or self.future is None:
            return
        if not self.future.done():
            self.send_job = self.root.after(6 if self.pending else (10 if self.music else 24), self.check_send)
            return
        output = self.future
        error = output.exception()
        if isinstance(error,DeviceUnavailable) and getattr(self,"health",None):
            self.health.lost("设备通信中断")
        self.future = None
        if self.reset_requested:
            self.reset_requested = False
            self.pending = None
            self.retry_sd()
            return
        result = output.result() if error is None else None
        if result is not None and result.preview is not None:
            if not self.preview_allowed():
                # A render already in flight may finish after the preview is hidden.
                theme_panel.preview_art.cache_clear()
                reading_page.cache_clear()
            elif self.pending is None:
                self.draw_preview(result.preview)
        if self.autosend and error:
            self.autosend = False
            if self.edge_mouse:
                self.edge_mouse.leave(restore=False)
            self.executor.submit(self.reset_device)
            self.full_player.lyrics.disable()
            self.pending = None
            self.connection_changed("offline")
            self.note.set(str(error))
            recoverable=isinstance(error,DeviceUnavailable) or (
                isinstance(error,OSError) and not isinstance(error,FileNotFoundError) and self.retries<2)
            if recoverable and self.resume_job is None:
                self.retries += 1
                delay=min(8000,400*2**min(self.retries-1,5))
                self.reconnect_job=self.root.after(delay,self.reconnect)
        elif self.autosend:
            if getattr(self,"health",None) and self.resume_job is None:
                self.health.success()
            self.connection_changed("online",result.status)
            self.retries = 0
            self.absent_since=None
            if (self.pending is None and max(result.interval, self.refresh_interval) >= 5000
                    and self.refresh_interval != result.interval and self.refresh_job is not None):
                self.root.after_cancel(self.refresh_job)
                self.refresh_job = self.root.after(result.interval,self.refresh_theme)
            self.refresh_interval = result.interval
            if self.economical and result.interval==125 and not self.music:
                self.refresh_interval=200
            if self.pending is not None:
                self.start_send()
            elif self.edge_mouse and self.edge_mouse.point:
                self.note.set("鼠标穿屏中 · 右键或 Esc 返回电脑")
            elif self.screen_off is True:
                self.parked = True
                if self._ui is not None and not self.standby:
                    self._ui.invalidate()
                self.note.set("小屏已息屏，点亮屏恢复当前模式。")
            elif self.standby:
                status = "锁屏待机 · "+result.status
                if self.note.get() != status:
                    self.note.set(status)
            elif self.dashboard:
                self.note.set("AI 任务监控中心 · Codex / agy · End 返回上一模式")
            elif self.music:
                lyrics = self.full_player.lyrics
                track = lyrics.selected()
                info = (lyrics.source(), bool(track and track.estimated), bool(track and track.manual),
                        bool(track and track.lines))
                if info != self.music_info:
                    self.music_info = info
                    if self._ui is not None and not self._ui.view:
                        self._ui.invalidate_controls()
                note = self.hotkey_error or result.status + "。End 返回上一模式。"
                if self.note.get() != note:
                    self.note.set(note)
                if not self.video_failed and result.interval==20:
                    self.compose(periodic=True)
            elif self.fullscreen:
                status = self.hotkey_error or f"全屏 · {self.full_theme.get()} · {result.status}。"
                if self.note.get() != status:
                    self.note.set(status)
            else:
                status = self.hotkey_error or f"{result.status}。↑ / ↓ 按行滚动，End 切换显示，Ctrl+G 跳章。"
                if self.note.get() != status:
                    self.note.set(status)

    def prune_cache(self):
        self.cleanup_job = self.root.after(60_000, self.prune_cache)
        self.health.sample((self.screen_mode,self.root.state(),self.standby,self.screen_off))
        now=time.monotonic()
        if now<getattr(self,"prune_due",0):
            return
        self.prune_due=now+6*3600
        from cache_policy import prune
        self.monitor_pool.submit(prune, APP_DIR/".theme-cache", BOOK_CACHE,
                                 getattr(self,"text_path",None), self.full_player.asset)

    def schedule_save(self):
        # Save after two quiet seconds, or five seconds of continuous scrolling.
        if self.dirty_since is None:
            self.dirty_since = time.monotonic()
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
        delay = min(2000,max(1,int(1000*(5-time.monotonic()+self.dirty_since))))
        self.save_job = self.root.after(delay,self.save_progress)

    def save_settings(self):
        self.setting_notice=True
        self.save_progress()

    def save_progress(self):
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
            self.save_job = None
        self.dirty_since = None
        self.state["_preferences"] = {
            "mouse_edge":self.edge, "preview_visible":self.preview_visible,
            "preview_pinned":self.preview_pinned,
            "desktop_layout":dict(self.desktop_layout),
            "auto_updates":getattr(self,"auto_updates",False),"last_checked":getattr(self,"last_checked",0),
            "layout":self.style.save(),"chapter_bar":self.progress_mode.get()!="隐藏",
            "progress_mode":self.progress_mode.get(),
            "reading_brightness":self.reading_light, "full_brightness":self.full_light,
            "lock_off":self.lock_off, "exit_off":self.exit_off,
            "lock_animation":self.lock_animation.get(),
            "lock_scene":self.lock_scene.get(),
            "ai_alerts": self.alerts.get(), "encoder": self.backend,"delta":self.delta.get(),
            "before_music": "reading" if self.before_music else "fullscreen",
            "reading_ai": self.reading_ai.get(), "fullscreen_ai": self.fullscreen_ai.get(),
            "lyric_delays_ms": self.full_player.lyrics.offsets,
            "lyric_folder": self.full_player.lyrics.folder,
            "cloud_song_lyrics": self.full_player.lyrics.cloud_enabled,
            "reading_lyrics": self.reading_lyrics.get(),
            "fullscreen_lyrics": self.fullscreen_lyrics.get(),
            "side": self.side.get(), "palette": self.palette.get(), "hotkeys_v2": self.hotkey_pair,
            "font_size": self.layout_size, "scroll_step": int(self.scroll_step.get()),
            "full_theme": self.full_theme.get(), "screen_mode": self.screen_mode,
            "theme_flip": self.theme_flip.get(), "reading_flip": self.flip.get(),
        }
        notify=getattr(self,"setting_notice",False)
        self.setting_notice=False
        try:
            if write_state(self.state) is False:
                self.health.config_event("主文件已保存，备份更新失败")
        except OSError as error:
            self.root.loadtk()
            messagebox.showwarning("阅读进度未保存", str(error))
        else:
            if notify and self._ui is not None and not self.closing:
                self._ui.saved("设置已保存")

    def show_window(self):
        if self.edge_mouse:
            self.edge_mouse.leave()
        self.ensure_ui()
        if self.tray_search:
            self.tray_search.cancel()
        self.desktop.set_chapter_key(False)
        if self.path and self.chapter_key is None:
            self.start_chapter_scan(self.path,self.encoding,tuple(self.signature))
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.ui.invalidate()
        self.compose()

    def minimize_to_background(self):
        if self.closing:
            return
        self.save_progress()
        if self.desktop.in_tray:
            self.root.withdraw()
        else:
            self.root.iconify()
        if self._ui is not None:self._ui.release()
        self.thumb = self.image = None
        reading_page.cache_clear()
        theme_panel.clear_background()

    def close(self):
        if self.closing:
            return
        self.closing = True
        if self.edge_mouse:
            self.edge_mouse.stop()
        self.import_stop.set()
        self.autosend = False
        self.cancel_hotkey_retry()
        if self.tray_search:
            self.tray_search.cancel()
        self.desktop.close()
        for job in (self.resume_job,self.reconnect_job,self.refresh_job,self.status_job,self.cleanup_job,self.light_job):
            if job is not None:
                self.root.after_cancel(job)
        self.chapter_cancel.set()
        self.save_progress()
        self.pending = None
        self.full_player.lyrics.stop.set()
        self.full_player.lyrics.disable()
        self.executor.submit(self.stop_audio)
        self.monitor_pool.shutdown(wait=False,cancel_futures=True)
        self.executor.shutdown(wait=True)
        if self.sensors:
            self.sensors.close()
            self.sensors = None
        try:
            if self.took_screen:
                if self.exit_off:
                    if not self.parked:
                        self.park_display()
                else:
                    asset = self.standby_source()[1] or sd_theme.native_clip(sd_theme.FULL, self.theme_flip.get())
                    if self.player.leave_playing(asset):
                        self.apply_light(self.full_light)
                    else:
                        self.park_display()
        except (OSError, ValueError):
            # A missing card or failed stream must not leave private content on screen.
            try:
                set_brightness(0)
            except OSError:
                pass
        finally:
            self.full_player.reset()
            self.player.retry()
            close_session()
        if getattr(self,"health",None):
            self.health.close()
        self.root.destroy()

if __name__ == "__main__":
    if sys.argv[1:] == ["--check-device"]:
        from installation import check_device
        sys.exit(check_device())
    # Establish physical pixels before any Tk or tray HWND is created.
    if sys.platform=="win32":
        import ctypes
        user32 = ctypes.windll.user32
        if not hasattr(user32,"SetProcessDpiAwarenessContext") or not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            user32.SetProcessDPIAware()
    instance = single_instance()
    if instance:
        try:
            order = sys.argv[1:]
            tray_start = "--tray" in order
            window = TrayRoot() if tray_start else tk.Tk()
            reader = Reader(window)
            candidate = next((Path(item) for item in order if not item.startswith("--")), None)
            path = candidate or reader.previous_book()
            if path:
                try:
                    if candidate:
                        path=bookshelf.library_copy(BOOK_CACHE,path)
                    reader.open_book(path, start_display=False)
                except (OSError,ValueError) as exc:
                    if not tray_start:messagebox.showerror("无法打开小说",str(exc))
            if candidate and reader.path:
                reader.select_screen_mode(False)
            else:
                reader.select_screen_mode(reader.screen_mode!="reading" or not reader.path,
                    music=reader.screen_mode=="music",dashboard=reader.screen_mode=="ai")
            if tray_start and not reader.desktop.in_tray:
                reader.show_window()
            if getattr(sys,"frozen",False):
                from recovery import guard
                guard_process=guard(APP_DIR, "--recovered" in order)
            window.mainloop()
        finally:
            close_handle(instance)
        if reader.pending_install:
            import reader_update
            reader_update.launch(reader.pending_install)
