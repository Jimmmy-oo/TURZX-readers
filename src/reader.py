"""A low-memory TXT reader for the TURZX 8.8-inch USB screen."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
import codecs
import io
import zlib
import struct
import json
import os
import queue
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageDraw, ImageFont
from music_panel import render_music, release_music, banner
import book_cache
from ai_status import Watch
import chapters
import live_video
import hotkeys
import sd_theme
import theme_panel
from overlay_layers import reading_metrics
from desktop_controls import DesktopControls, single_instance, close_handle
from installation import remote_enabled, system_font
from telemetry import Sensors
from fullscreen_theme import FullscreenTheme, Playback
from vendor_theme import catalog
from turzx_usb import DeviceUnavailable, close_session, display_image

WIDTH, HEIGHT, PANE = 1920, 480, 640
MIRROR_WIDTH = WIDTH - PANE
MARGIN = 27
TEXT_HEIGHT = 445
FONT_SIZES = (26, 30, 32, 36, 40, 44)
SCROLL_STEPS = tuple(range(2, 10))
DEFAULT_STEP = 5
LINE_HISTORY_LIMIT = 2048
LEGACY_HISTORY_LIMIT = 200
FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
APP_DIR = (Path(sys.executable) if getattr(sys, "frozen", False) else Path(__file__)).parent
STATE = APP_DIR / "reading-progress.json"
BOOK_CACHE = APP_DIR / "reader-cache"
DEFAULT_THEME = "魅蓝 CN（内置）"
CARD_PREFIX = "SD · "
LOOP_THEME = "魅蓝 CN（纯动画 · SD 优先）"
NO_LINE_START = "、。，．·：；！？）》」』】〕〉…—％，。；：?!,.;:%)]}"
NO_LINE_END = "（《「『【〔〈([{"
PALETTES = {
    "羊皮纸": ("#f0e7d7", "#25201b"),
    "白色": ("#ffffff", "#1d1d1d"),
    "黑色": ("#101010", "#eeeeee"),
    "护眼绿": ("#d9e9d3", "#263927"),
}

@lru_cache(maxsize=10)
def font(size):
    return ImageFont.truetype(system_font(FONTS), size, layout_engine=ImageFont.Layout.BASIC)

@lru_cache(maxsize=8192)
def advance(size, character):
    return font(size).getlength(character)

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

def break_line(text, start, size):
    width = 0
    position = start
    while position < len(text):
        character = text[position]
        if character == "\n":
            return text[start:position], position + 1
        width += advance(size, character)
        if width > PANE - MARGIN * 2 - 3:
            break
        position += 1
    end = max(start + 1, position)
    if end < len(text) and end - start > 2:
        if text[end] in NO_LINE_START or text[end - 1] in NO_LINE_END:
            end -= 1
        elif text[end - 1].isascii() and text[end - 1].isalnum() and text[end].isascii() and text[end].isalnum():
            space = text.rfind(" ", max(start, end - 12), end)
            if space > start:
                end = space + 1
    if end < len(text) and text[end] == "\n":
        return text[start:end], end + 1
    return text[start:end], end

def visible_lines(size):
    return TEXT_HEIGHT // round(size * 1.5)


def read_lines(path, encoding, offset, size, limit):
    """Lay out a short text window and record each wrapped line's seek cookie."""
    with path.open(encoding=encoding) as book:
        book.seek(offset)
        text = book.read(8192).replace("\t", "\u3000")
        book.seek(offset)
        lines, offsets = [], []
        position = 0
        while position < len(text) and len(lines) < limit:
            offsets.append(book.tell())
            line, end = break_line(text, position, size)
            lines.append(line.rstrip())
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
def reading_page(lines, size, palette):
    background, foreground = PALETTES[palette]
    page = Image.new("RGB", (PANE, HEIGHT), background)
    draw = ImageDraw.Draw(page)
    pitch = round(size * 1.5)
    top = (HEIGHT - (visible_lines(size) - 1) * pitch - size) // 2
    for row, line in enumerate(lines):
        draw.text((MARGIN, top + row * pitch), line, font=font(size),
                  fill=foreground, anchor="lt")
    return page


def render(lines, size, palette, side, metrics=None, theme_frame=0, *, overlay=False, lyrics=None, notice=""):
    image = Image.new("RGBA" if overlay else "RGB", (WIDTH, HEIGHT))
    origin = MIRROR_WIDTH if side == "右侧" else 0
    image.paste(reading_page(tuple(lines), size, palette), (origin, 0))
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

def load_state():
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

class Reader:
    def __init__(self, root):
        self.root = root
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
        self.local_themes = catalog(APP_DIR)
        self.card_themes = ()
        self.card_job = None
        self.lines = []
        self.sensors = None
        self.dial_shown = None
        self.refresh_interval = 167
        self.reconnect_job = None
        self.chapter_loading = False
        self.chapter_key = None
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
        self.state = load_state()
        preferences = self.state.get("_preferences", {})
        if not isinstance(preferences, dict):
            preferences = {}
        self.screen_mode = preferences.get("screen_mode")
        if self.screen_mode not in ("reading","fullscreen","music","ai"):
            self.screen_mode = "fullscreen"
        self.before_music = preferences.get("before_music") == "reading"
        self.delta = tk.StringVar(value=preferences.get("delta") if preferences.get("delta") in
                                  ("qsv","nvenc","x264") else "")
        backend = preferences.get("encoder")
        self.encoder_choice = tk.StringVar(value=backend if backend in ("qsv","nvenc","x264","loop-qsv","loop-nvenc") else "loop")
        self.backend = self.encoder_choice.get()
        saved_keys = preferences.get("hotkeys_v2", hotkeys.DEFAULTS)
        try:
            self.hotkey_pair = tuple(saved_keys)
            self.parse_hotkeys(self.hotkey_pair)
        except (TypeError, ValueError):
            self.hotkey_pair = hotkeys.DEFAULTS

        self.text_encoding = tk.StringVar(value="自动编码")
        saved_size = preferences.get("font_size")
        self.layout_size = saved_size if type(saved_size) is int and saved_size in FONT_SIZES else 32
        self.size = tk.StringVar(value=str(self.layout_size))
        saved_step = preferences.get("scroll_step")
        if type(saved_step) is int and saved_step == 1:
            saved_step = SCROLL_STEPS[0]
        step_value = saved_step if type(saved_step) is int and saved_step in SCROLL_STEPS else DEFAULT_STEP
        self.scroll_step = tk.StringVar(value=str(step_value))
        saved_palette = preferences.get("palette")
        self.palette = tk.StringVar(value=saved_palette if isinstance(saved_palette, str) and saved_palette in PALETTES else "羊皮纸")
        side=preferences.get("side")
        self.side=tk.StringVar(value=side if side in ("左侧","右侧") else "右侧")
        self.flip = tk.BooleanVar(value=preferences.get("reading_flip") is not False)
        theme = preferences.get("full_theme")
        if not isinstance(theme, str) or (theme not in self.local_themes and theme!=LOOP_THEME and not theme.startswith(CARD_PREFIX)):
            theme = DEFAULT_THEME
        self.full_theme = tk.StringVar(value=theme)
        self.theme_flip = tk.BooleanVar(value=preferences.get("theme_flip") is not False)
        self.chapter_text = tk.StringVar()
        self.chapter_note = tk.StringVar(value="输入章号或选择章节")
        self.note = tk.StringVar(value="请选择要显示的模式")
        self.update_theme_choices()
        self.refresh_job=root.after(160, self.refresh_theme)
        for key in ("<Left>", "<Prior>", "<Shift-space>"):
            root.bind(key, self.key_previous)
        for key in ("<Right>", "<Next>", "<space>"):
            root.bind(key, self.key_next)
        root.bind("<Control-g>", self.focus_chapter)
        root.bind("<Home>", lambda e:self.first() if self.reading_keys() else None)
        root.bind("<Control-o>",self.open_dialog)
        legacy = preferences.get("lyrics") is not False
        self.reading_lyrics = tk.BooleanVar(value=preferences.get("reading_lyrics", legacy) is True)
        self.fullscreen_lyrics = tk.BooleanVar(value=preferences.get("fullscreen_lyrics", legacy) is True)
        self.reading_ai = tk.BooleanVar(value=preferences.get("reading_ai") is True and not self.reading_lyrics.get())
        self.fullscreen_ai = tk.BooleanVar(value=preferences.get("fullscreen_ai") is True and not self.fullscreen_lyrics.get())
        self.alerts = tk.BooleanVar(value=preferences.get("ai_alerts") is True)
        from desktop_ui import Desktop
        self.ui=Desktop(self,DEFAULT_THEME,PALETTES,FONT_SIZES,SCROLL_STEPS)
        root.after(900, self.check_status)
        root.protocol("WM_DELETE_WINDOW", self.minimize_to_background)
        self.desktop = DesktopControls(root, self.show_window, self.close, self.desktop_key,
                                       enable_remote=remote_enabled(APP_DIR))
        self.tray_search = None
        self.desktop.on_chapter = self.open_chapter
        self.desktop.on_mode = self.ui.mode
        self.desktop.on_resume = self.schedule_resume
        self.desktop.on_panel = self.panel_changed
        root.bind("<Map>", self.window_visibility, add="+")
        root.bind("<Unmap>", self.window_visibility, add="+")
        self.sync_chapter_key()
        self.start_hotkeys()

    def change_delta(self):
        self.save_progress()
        if self.autosend and not (self.music or self.dashboard):
            self.retry_sd()

    def show_sd_loop(self):
        self.full_theme.set(LOOP_THEME)
        self.select_full_theme()

    def panel_changed(self,arrived):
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
        self.save_progress()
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
        self.save_progress()
        self.compose()

    def show_status(self):
        messagebox.showinfo("AI · 最近可见记录", (self.watch.summary if self.alerts.get() or self.dashboard or self.ai_visible()
            else "任务状态提醒已关闭") + "\n\n仅显示本机最近记录，未接入的任务不会显示。")

    def check_status(self):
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
        self.root.after(5000 if self.economical else 2000, self.check_status)

    @staticmethod
    def scan_watch(watch):
        watch.scan()
        return watch

    def open_dialog(self, _event=None):
        filename = filedialog.askopenfilename(filetypes=[("小说", "*.txt *.epub"), ("EPUB 电子书","*.epub"), ("TXT 小说", "*.txt"), ("所有文件", "*.*")])
        if filename:
            try:
                self.open_book(Path(filename))
            except (OSError, ValueError) as exc:
                messagebox.showerror("无法打开小说", str(exc))

    def refresh_theme(self):
        if self.closing:
            return
        if self.autosend:
            self.compose(periodic=True)
        self.refresh_job=self.root.after(self.refresh_interval if self.autosend else 650, self.refresh_theme)

    def export_page(self):
        if self.fullscreen and not self.music and not self.dashboard and (self.theme_source() or ("",))[0] in ("sd","loop"):
            self.note.set("小屏独立播放时无法导出预览。")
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

    def open_book(self, path, start_display=True):
        path = path.resolve()
        choice = self.text_encoding.get()
        encoding = {"UTF-8": "utf-8-sig", "GB18030": "gb18030", "UTF-16": "utf-16"}.get(choice)
        metadata = path.stat()
        signature = [metadata.st_size, metadata.st_mtime_ns]
        if path.suffix.lower() == ".epub":
            text_path = book_cache.epub(BOOK_CACHE, path, signature)
            encoding = "utf-8"
        else:
            text_path = path
            if encoding is None:
                encoding = encoding_for(path)
        self.text_path = text_path
        entry = self.state.get(str(path), {})
        if (not isinstance(entry, dict) or entry.get("signature") != signature
                or entry.get("encoding", encoding) != encoding):
            entry = {}
        restored = entry.get("history", [0])
        if not valid_offsets(restored, LEGACY_HISTORY_LIMIT):
            restored = [0]
        line_history = entry.get("line_history")
        self.path, self.encoding, self.signature = path, encoding, signature
        if (entry.get("line_size") == self.layout_size
                and valid_offsets(line_history, LINE_HISTORY_LIMIT)
                and line_history[-1] == restored[-1]):
            self.history = line_history
            self.legacy_history = restored[:-1]
        else:
            self.history = [restored[-1]]
            self.legacy_history = restored[:-1]
        page_number = entry.get("page", 1)
        self.page_number = page_number if type(page_number) is int and page_number > 0 else 1
        self.state["_last_book"] = str(path)
        if start_display or self.root.state()!="withdrawn" or self.screen_mode=="reading":
            self.start_chapter_scan(path, encoding, tuple(signature))
        else:
            self.chapter_cancel.set()
            self.chapter_key=None
            self.chapter_by_title.clear()
            self.chapter_by_number.clear()
        self.root.focus_set()
        self.ui.invalidate()
        self.refresh()
        if start_display:
            self.select_screen_mode(False)

    def previous_book(self):
        saved = self.state.get("_last_book")
        if not saved:
            saved = next((book for book in reversed(self.state) if not book.startswith("_")), None)
        path = Path(saved) if isinstance(saved, str) and saved else None
        return path if path and path.is_file() else None

    def start_chapter_scan(self, path, encoding, signature):
        key = path, encoding, signature
        if key == self.chapter_key:
            return
        self.chapter_key = key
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
                result = book_cache.chapter_index(BOOK_CACHE,path,text_path,encoding,signature,stop,chapters.scan)
            except (OSError, ValueError) as error:
                result = error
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
        for chapter in result:
            self.chapter_by_number.setdefault(chapter.number, chapter)
            title = chapter.title
            if title in self.chapter_by_title:
                title = f"{title}（位置 {chapter.offset}）"
            self.chapter_by_title[title] = chapter
        self.chapter_note.set(f"{len(result)} 章" if result else "未识别到数字章名")

    def window_visibility(self, event):
        if event.widget is self.root and not self.closing:
            self.root.after_idle(self.sync_chapter_key)

    def sync_chapter_key(self):
        if self.closing:
            return
        hidden = self.root.state() in ("withdrawn", "iconic")
        if not hidden and self.tray_search:
            self.tray_search.cancel()
        # Respect an existing custom Ctrl+G even if its mode is currently inactive.
        available = hotkeys.parse("Ctrl+G") not in (hotkeys.parse(k) for k in self.hotkey_pair)
        self.desktop.set_chapter_key(hidden and available)

    def open_chapter(self):
        if self.closing:
            return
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
        self.chapter_note.set(f"已跳到第 {chapter.number} 章")
        self.refresh()
        return "break"

    @staticmethod
    def parse_hotkeys(keys):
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
        if self.desktop.local_filter is not None:
            self.desktop.local_filter.set_reading(self.path and not self.fullscreen)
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
        if self.closing:
            return
        grab=self.root.grab_current()
        if grab is not None:
            if action in (hotkeys.PREVIOUS,hotkeys.NEXT) and hasattr(grab,"step_selection"):
                grab.step_selection(-1 if action==hotkeys.PREVIOUS else 1)
            return
        if self.ui.chapter.editing() and action in (hotkeys.PREVIOUS,hotkeys.NEXT):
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
        self.save_progress()

    def reading_keys(self):
        return self.path and not self.fullscreen and not self.ui.view and not self.ui.chapter.editing()

    def key_previous(self, event):
        if self.reading_keys():
            self.previous()
            return "break"

    def key_next(self, event):
        if self.reading_keys():
            self.next()
            return "break"

    def settings_changed(self, _event=None):
        self.root.focus_set()
        size = int(self.size.get())
        if size != self.layout_size:
            # Keep spaced anchors so backward scrolling can re-wrap in the new size.
            anchors = self.legacy_history + self.history[:-1:visible_lines(self.layout_size)]
            self.legacy_history = anchors[-(LEGACY_HISTORY_LIMIT - 1):]
            self.history = [self.history[-1]]
            self.layout_size = size
        self.refresh()
        self.save_progress()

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
                                        3 * visible_lines(FONT_SIZES[0]))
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
        if not self.path:
            return
        shown = visible_lines(self.layout_size)
        try:
            lines, offsets = read_lines(getattr(self,"text_path",self.path), self.encoding, self.history[-1], self.layout_size,
                                        shown + max(SCROLL_STEPS))
        except (OSError, ValueError) as exc:
            self.forward_offsets = []
            self.note.set("无法按当前编码读取，请在上方选择 TXT 编码。" if isinstance(exc, UnicodeError)
                          else f"读取页面失败：{exc}")
            return
        self.lines = lines[:shown] or ["文件没有正文。"]
        self.forward_offsets = offsets[1:1 + max(0, len(offsets) - shown)]
        self.state[str(self.path)] = {
            "signature": self.signature, "encoding": self.encoding,
            "history": [*self.legacy_history, self.history[-1]], "page": self.page_number,
            "line_history": self.history.copy(), "line_size": self.layout_size,
        }
        self.compose()

    def theme_source(self):
        selection = self.full_theme.get()
        if selection==LOOP_THEME:
            return "loop",None
        if selection.startswith(CARD_PREFIX):
            return "sd", selection[len(CARD_PREFIX):]
        if selection in self.local_themes:
            return "file", self.local_themes[selection]
        return None

    def update_theme_choices(self):
        choices = (DEFAULT_THEME, LOOP_THEME, *self.local_themes, *self.card_themes)
        selection = self.full_theme.get()
        if selection.startswith(CARD_PREFIX) and selection not in choices:
            choices += (selection,)
        self.theme_names=choices
        if hasattr(self,"ui"):self.ui.invalidate()

    def output_flip(self):
        return self.theme_flip.get() if self.fullscreen else self.flip.get()

    def apply_theme_flip(self):
        self.save_progress()
        if self.fullscreen:
            self.select_screen_mode(True, music=self.music, dashboard=self.dashboard)

    def select_full_theme(self, _event=None):
        if self.screen_mode=="fullscreen":
            self.save_progress()
        self.image = self.thumb = None
        self.ui.preview()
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
        return sd_theme.install_turn(turn.clip)

    def finish_turn(self,turn):
        if self.closing:
            return
        if not self.card_job.done():
            self.root.after(80,self.finish_turn,turn)
            return
        job,self.card_job=self.card_job,None
        try:
            name=CARD_PREFIX+job.result()
        except (OSError,ValueError) as error:
            messagebox.showwarning("保存唱片失败",str(error))
            return
        if name not in self.card_themes:
            self.card_themes+= (name,)
        self.update_theme_choices()
        if self.music and self.turn is turn:
            self.full_theme.set(name)
            self.select_full_theme()

    def read_card_themes(self):
        if self.card_job is not None:
            return
        if self.music:
            self.executor.submit(self.stop_audio)
        self.card_job = self.executor.submit(sd_theme.list_videos)
        self.note.set("正在读取小屏 SD 卡上的视频…")
        self.root.after(70, self.finish_card_themes)

    def finish_card_themes(self):
        if self.closing:
            return
        if not self.card_job.done():
            self.root.after(70, self.finish_card_themes)
            return
        job, self.card_job = self.card_job, None
        try:
            self.card_themes = tuple(CARD_PREFIX + name for name in job.result())
        except OSError as error:
            self.note.set("读取失败 · "+str(error))
            return
        self.update_theme_choices()
        messagebox.showinfo("SD 卡视频", f"已找到 {len(self.card_themes)} 个视频。请在全屏主题下拉列表选择。")

    def draw_preview(self, image):
        self.image = image
        self.ui.preview()
        self.preview_due = time.monotonic() + (.2 if self.music and not self.economical else 1.0)

    def ai_visible(self):
        if self.music or getattr(self,"dashboard",False):
            return False
        if self.fullscreen and hasattr(self,"full_theme") and (self.full_theme.get()==LOOP_THEME or self.full_theme.get().startswith(CARD_PREFIX)):
            return False
        flag = getattr(self,"fullscreen_ai" if self.fullscreen else "reading_ai",None)
        return bool(flag and flag.get())

    def change_header(self, fullscreen, ai_selected):
        words,ai = ((self.fullscreen_lyrics,self.fullscreen_ai) if fullscreen
                    else (self.reading_lyrics,self.reading_ai))
        selected,other = (ai,words) if ai_selected else (words,ai)
        if selected.get():
            other.set(False)
        self.save_progress()
        if self.fullscreen==fullscreen and not self.music and not self.dashboard:
            self.compose()

    def compose(self, periodic=False):
        if not self.fullscreen and not self.path:
            return
        if periodic and self.future is not None:
            return
        now = time.monotonic()
        visible = self.root.state() not in ("iconic", "withdrawn") and not getattr(getattr(self,"ui",None),"view",None)
        preview = visible and (not periodic or (now>=self.preview_due and not self.economical))
        values = (tuple(self.lines), int(self.size.get()), self.palette.get(), self.side.get())
        frame = int(now * theme_panel.FPS)
        source = (self.theme_source() or ("builtin", None)) if self.fullscreen else None
        if getattr(self,"dashboard",False):
            source = ("ai",self.watch.snapshot)
        elif self.music:
            source = ("music", None)
        lyrics = self.fullscreen_lyrics if self.fullscreen else self.reading_lyrics
        ai_pair = self.watch.compact() if self.ai_visible() else None
        self.frame = ScreenOutput(values,self.fullscreen,self.output_flip(),frame,source,preview,
                                  bool(lyrics.get() and not ai_pair),ai_pair=ai_pair,delta=self.delta.get())
        if self.autosend:
            self.queue_frame()
        elif preview and not self.fullscreen:
            self.draw_preview(render(*values, self.dial_shown, frame))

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
            self.refresh_job=self.root.after(125,self.refresh_theme)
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
            self.screen_mode = mode
            self.save_progress()
        if hasattr(self,"ui"):self.ui.changed(mode)
        self.compose()

    def retry_sd(self):
        if self.closing:
            return
        if self.future is not None:
            self.reset_requested = True
            return
        self.executor.submit(self.reset_device)
        self.select_screen_mode(self.fullscreen or not self.path, music=self.music, dashboard=self.dashboard)

    def reset_device(self):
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
            return encode_overlay(render_music(view,details,frame.notice,foreground=True),frame.flip)
        overlay=(view[5],round(view[3],1),view[4],details[2:] if details else (),frame.notice)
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
            theme_panel.animation.cache_clear()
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
        self.low_priority_render()
        if frame.source and frame.source[0] in ("music","ai"):
            return self.special_screen(frame)
        self.stop_audio()
        self.static_key=None
        if not frame.lyrics or (frame.source and frame.source[0] != "builtin"):
            self.full_player.lyrics.disable()
        delta=(APP_DIR,frame.delta) if frame.delta and not self.economical else None
        if frame.source and frame.source[0] in ("sd","loop"):
            self.full_player.layers.clear()
            if self.sensors is not None:
                self.sensors.close()
                self.sensors = None
        else:
            if self.sensors is None:
                self.sensors = Sensors(theme_panel.CpuLoad())
            self.dial_shown = self.sensors.sample(full=frame.fullscreen)
        metrics = self.dial_shown
        if frame.fullscreen:
            if self.full_player.key is None:
                reading_page.cache_clear()
            result = self.full_player.present(frame.source, frame.flip, metrics, frame.animation, frame.preview, frame.lyrics, frame.notice,frame.ai_pair,delta)
            if frame.ai_pair and frame.source[0] not in ("sd","loop"):
                result.status += " · AI 状态"
            elif self.full_player.caption:
                result.status += " · 洛雪歌词"
        else:
            if self.full_player.key is not None:
                self.full_player.reset()
            side = frame.values[3]
            asset = sd_theme.native_clip(sd_theme.READ_RIGHT if side == "右侧" else sd_theme.READ_LEFT, frame.flip)
            caption = self.full_player.lyrics.current() if frame.lyrics else frame.ai_pair
            key = frame.values, reading_metrics(metrics, caption), caption, frame.notice

            def overlay():
                def original():
                    return encode_overlay(render(*frame.values, metrics, None, overlay=True,
                                                 lyrics=caption, notice=frame.notice), frame.flip)
                data = self.full_player.layers.encode(metrics, frame.flip, caption, frame.notice,
                                                      original, frame.values, reading_page)
                if not frame.preview:
                    reading_page.cache_clear()
                return data

            native = self.player.present(asset, key, overlay, fps=32,delta=delta)
            if native:
                image = render(*frame.values, metrics, 0, lyrics=caption, notice=frame.notice) if frame.preview else None
                result = Playback(native[0], image, native[1])
            else:
                self.player.suspend()
                image = render(*frame.values, metrics, frame.animation, lyrics=caption, notice=frame.notice)
                display_image(encode_png(image, frame.flip))
                result = Playback("电脑本地动画", image if frame.preview else None, 167)
            if frame.ai_pair:
                result.status += " · AI 状态"
            elif caption:
                result.interval = min(result.interval, 125)
                result.status += " · 洛雪歌词"
        self.took_screen = True
        return result

    def queue_frame(self):
        self.pending = self.frame
        if self.future is None:
            self.start_send()
        elif self.future.done():
            self.root.after_cancel(self.send_job)
            self.check_send()

    def start_send(self):
        frame, self.pending = self.pending, None
        self.future = self.executor.submit(self.send_current_frame, frame)
        self.send_job = self.root.after(10 if self.music else 32, self.check_send)

    def check_send(self):
        if self.closing or self.future is None:
            return
        if not self.future.done():
            self.send_job = self.root.after(6 if self.pending else (10 if self.music else 24), self.check_send)
            return
        output = self.future
        error = output.exception()
        self.future = None
        if self.reset_requested:
            self.reset_requested = False
            self.pending = None
            self.retry_sd()
            return
        result = output.result() if error is None else None
        if (result is not None and result.preview is not None and self.pending is None
                and self.root.state() not in ("iconic", "withdrawn")):
            self.draw_preview(result.preview)
        if self.autosend and error:
            self.autosend = False
            self.executor.submit(self.reset_device)
            self.full_player.lyrics.disable()
            self.pending = None
            self.ui.connected("offline")
            self.note.set(str(error))
            recoverable=isinstance(error,DeviceUnavailable) or (
                isinstance(error,OSError) and not isinstance(error,FileNotFoundError) and self.retries<2)
            if recoverable and self.resume_job is None:
                self.retries += 1
                delay=min(8000,400*2**min(self.retries-1,5))
                self.reconnect_job=self.root.after(delay,self.reconnect)
        elif self.autosend:
            self.ui.connected("online",result.status)
            self.retries = 0
            self.absent_since=None
            self.refresh_interval = result.interval
            if self.economical and result.interval==125 and not self.music:
                self.refresh_interval=200
            if self.pending is not None:
                self.start_send()
            elif self.dashboard:
                self.note.set("AI 任务监控中心 · Codex / agy · End 返回上一模式")
            elif self.music:
                self.note.set(self.hotkey_error or result.status + "。End 返回上一模式。")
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

    def save_progress(self):
        self.state["_preferences"] = {
            "ai_alerts": self.alerts.get(), "encoder": self.backend,"delta":self.delta.get(),
            "before_music": "reading" if self.before_music else "fullscreen",
            "reading_ai": self.reading_ai.get(), "fullscreen_ai": self.fullscreen_ai.get(),
            "reading_lyrics": self.reading_lyrics.get(),
            "fullscreen_lyrics": self.fullscreen_lyrics.get(),
            "side": self.side.get(), "palette": self.palette.get(), "hotkeys_v2": self.hotkey_pair,
            "font_size": self.layout_size, "scroll_step": int(self.scroll_step.get()),
            "full_theme": self.full_theme.get(), "screen_mode": self.screen_mode,
            "theme_flip": self.theme_flip.get(), "reading_flip": self.flip.get(),
        }
        try:
            temporary = STATE.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
            temporary.replace(STATE)
        except OSError as error:
            messagebox.showwarning("阅读进度未保存", str(error))

    def show_window(self):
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
        self.ui.release()
        self.thumb = self.image = None
        reading_page.cache_clear()
        theme_panel.animation.cache_clear()

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.autosend = False
        self.cancel_hotkey_retry()
        if self.tray_search:
            self.tray_search.cancel()
        self.desktop.close()
        for job in (self.resume_job,self.reconnect_job,self.refresh_job):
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
        try:
            if self.took_screen:
                source = self.theme_source() or ("builtin", None)
                self.full_player.leave_playing(source, self.theme_flip.get(), self.dial_shown)
        except (OSError, ValueError):
            pass
        finally:
            self.full_player.reset()
            self.player.retry()
            close_session()
        self.root.destroy()

if __name__ == "__main__":
    if sys.argv[1:] == ["--check-device"]:
        from installation import check_device
        sys.exit(check_device())
    instance = single_instance()
    if instance:
        try:
            window = tk.Tk()
            order = sys.argv[1:]
            tray_start = "--tray" in order
            if tray_start:
                window.withdraw()
            reader = Reader(window)
            candidate = next((Path(item) for item in order if not item.startswith("--")), None)
            path = candidate or reader.previous_book()
            if path:
                try:
                    reader.open_book(path, start_display=False)
                except (OSError,ValueError) as exc:
                    if not tray_start:messagebox.showerror("无法打开小说",str(exc))
            if candidate and reader.path:
                reader.select_screen_mode(False)
            else:
                reader.select_screen_mode(reader.screen_mode!="reading" or not reader.path,
                    music=reader.screen_mode=="music",dashboard=reader.screen_mode=="ai")
            if tray_start and not reader.desktop.in_tray:
                window.iconify()
            window.mainloop()
        finally:
            close_handle(instance)
