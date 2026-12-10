"""A low-memory TXT reader for the TURZX 8.8-inch USB screen."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
import codecs
import io
import json
import os
import queue
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageFont, ImageTk
import chapters
import hotkeys
import sd_theme
import theme_panel
from desktop_controls import DesktopControls, single_instance, close_handle
from telemetry import Sensors
from fullscreen_theme import FullscreenTheme, Playback
from vendor_theme import catalog
from turzx_usb import display_image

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
DEFAULT_THEME = "魅蓝 CN（内置）"
CARD_PREFIX = "SD · "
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
    return ImageFont.truetype(str(FONTS / "msyh.ttc"), size, layout_engine=ImageFont.Layout.BASIC)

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


def render(lines, size, palette="羊皮纸", side="右侧", metrics=None, theme_frame=0,
           *, fullscreen=False, overlay=False):
    background, foreground = PALETTES[palette]
    image = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0)) if overlay else Image.new(
        "RGB", (WIDTH, HEIGHT), "#16191b")
    if fullscreen:
        theme_panel.draw_dial(image, 0, WIDTH, metrics, theme_frame, background=not overlay)
        return image
    draw = ImageDraw.Draw(image)
    origin = MIRROR_WIDTH if side == "右侧" else 0
    draw.rectangle((origin, 0, origin + PANE - 1, HEIGHT - 1), fill=background)
    theme_panel.draw_dial(image, 0 if origin else PANE, MIRROR_WIDTH, metrics, theme_frame, background=not overlay)
    pitch = round(size * 1.5)
    top = (HEIGHT - (visible_lines(size) - 1) * pitch - size) // 2
    for row, line in enumerate(lines):
        draw.text((origin + MARGIN, top + row * pitch), line,
                  font=font(size), fill=foreground, anchor="lt")
    return image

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

def encode_overlay(image, flip):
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
    asset: Path | None
    overlay: bytes
    source: tuple | None = None
    preview: bool = False

def load_state():
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

class Reader:
    def __init__(self, root):
        self.root = root
        root.title("图灵智显小说阅读器")
        root.minsize(650, 330)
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
        self.preview_due = 0
        self.player = sd_theme.Player()
        self.full_player = FullscreenTheme(APP_DIR, self.player, encode_live_frame)
        self.local_themes = catalog(APP_DIR)
        self.card_themes = ()
        self.card_job = None
        self.lines = []
        self.sensors = None
        self.dial_shown = None
        self.sensor_due = 0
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
        self.screen_mode = "reading" if preferences.get("screen_mode") == "reading" else "fullscreen"
        saved_keys = preferences.get("hotkeys_v2", hotkeys.DEFAULTS)
        try:
            self.hotkey_pair = tuple(saved_keys)
            self.parse_hotkeys(self.hotkey_pair)
        except (TypeError, ValueError):
            self.hotkey_pair = hotkeys.DEFAULTS

        body = ttk.Frame(root, padding=16)
        body.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(1, weight=1)
        ttk.Button(body, text="打开 TXT", command=self.open_dialog).grid(row=0, column=0, sticky="w")
        ttk.Button(body, text="导出 JPG", command=self.export_page).grid(row=0, column=2, sticky="e")
        self.text_encoding = tk.StringVar(value="自动编码")
        encodings = ttk.Combobox(body, textvariable=self.text_encoding,
                                values=("自动编码", "UTF-8", "GB18030", "UTF-16"),
                                width=10, state="readonly")
        encodings.grid(row=0, column=1, sticky="w", padx=10)
        encodings.bind("<<ComboboxSelected>>", self.encoding_changed)
        self.preview = ttk.Label(body, anchor="center")
        self.preview.configure(background="#16191b")
        self.preview.grid(row=1, column=0, columnspan=3, sticky="nsew", pady=12)
        controls = ttk.Frame(body)
        controls.grid(row=2, column=0, columnspan=3, sticky="ew")
        saved_size = preferences.get("font_size")
        self.layout_size = saved_size if type(saved_size) is int and saved_size in FONT_SIZES else 32
        self.size = tk.StringVar(value=str(self.layout_size))
        sizes = ttk.Combobox(controls, textvariable=self.size, values=FONT_SIZES,
                             width=4, state="readonly")
        sizes.pack(side="left")
        sizes.bind("<<ComboboxSelected>>", self.settings_changed)
        saved_step = preferences.get("scroll_step")
        if type(saved_step) is int and saved_step == 1:
            saved_step = SCROLL_STEPS[0]
        step_value = saved_step if type(saved_step) is int and saved_step in SCROLL_STEPS else DEFAULT_STEP
        self.scroll_step = tk.StringVar(value=str(step_value))
        saved_palette = preferences.get("palette")
        self.palette = tk.StringVar(value=saved_palette if isinstance(saved_palette, str) and saved_palette in PALETTES else "羊皮纸")
        colors = ttk.Combobox(controls, textvariable=self.palette, values=tuple(PALETTES), width=7, state="readonly")
        colors.pack(side="left", padx=4)
        colors.bind("<<ComboboxSelected>>", self.settings_changed)
        self.side = tk.StringVar(value="右侧")
        sides = ttk.Combobox(controls, textvariable=self.side, values=("左侧", "右侧"), width=4, state="readonly")
        sides.pack(side="left", padx=4)
        sides.bind("<<ComboboxSelected>>", self.settings_changed)
        self.flip = tk.BooleanVar(value=preferences.get("reading_flip") is not False)
        ttk.Checkbutton(controls, text="小说翻转 180°", variable=self.flip,
                        command=self.settings_changed).pack(side="left", padx=4)
        self.link_button = ttk.Button(controls, text="开启小屏显示", command=self.toggle_output)
        self.link_button.pack(side="right")
        ttk.Button(controls, text="快捷键", command=self.edit_hotkeys).pack(side="right", padx=8)
        options = ttk.Frame(body)
        options.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Label(options, text="每次滚动").pack(side="left")
        step = ttk.Combobox(options, textvariable=self.scroll_step, values=SCROLL_STEPS,
                            width=3, state="readonly")
        step.pack(side="left", padx=5)
        ttk.Label(options, text="行").pack(side="left")
        theme = preferences.get("full_theme")
        if not isinstance(theme, str) or (theme not in self.local_themes and not theme.startswith(CARD_PREFIX)):
            theme = DEFAULT_THEME
        self.full_theme = tk.StringVar(value=theme)
        self.theme_flip = tk.BooleanVar(value=preferences.get("theme_flip") is not False)
        self.theme_flip_button = ttk.Checkbutton(options, text="翻转 180°", style="Toolbutton",
                                                 variable=self.theme_flip, command=self.apply_theme_flip)
        self.theme_flip_button.pack(side="right", padx=(5, 0))
        self.theme_choice = ttk.Combobox(options, textvariable=self.full_theme, width=26, state="readonly")
        self.theme_choice.pack(side="right")
        ttk.Label(options, text="全屏主题").pack(side="right", padx=6)
        self.theme_choice.bind("<<ComboboxSelected>>", self.select_full_theme)
        self.update_theme_choices()

        chapter_controls = ttk.Frame(body)
        chapter_controls.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        self.chapter_text = tk.StringVar()
        self.chapter_entry = ttk.Combobox(chapter_controls, textvariable=self.chapter_text, width=32)
        self.chapter_entry.bind("<Return>", self.jump_chapter)
        self.chapter_entry.bind("<<ComboboxSelected>>", self.jump_chapter)
        ttk.Label(chapter_controls, text="跳章").pack(side="left")
        self.chapter_entry.pack(side="left", padx=8)
        ttk.Button(chapter_controls, text="跳转", command=self.jump_chapter).pack(side="left")
        self.chapter_note = tk.StringVar(value="输入章号或选择章节")
        ttk.Label(chapter_controls, textvariable=self.chapter_note).pack(side="left", padx=8)
        self.note = tk.StringVar(value="打开 TXT 后自动进入小屏阅读。")
        ttk.Label(body, textvariable=self.note, wraplength=610).grid(row=5, column=0, columnspan=3, sticky="w", pady=(10, 0))
        root.after(160, self.refresh_theme)
        for key in ("<Left>", "<Prior>", "<Shift-space>"):
            root.bind(key, self.key_previous)
        for key in ("<Right>", "<Next>", "<space>"):
            root.bind(key, self.key_next)
        root.bind("<Control-g>", self.focus_chapter)
        self.preview.bind("<MouseWheel>", self.wheel)
        root.bind("<Home>", self.first)
        root.bind("<Control-o>", self.open_dialog)
        menu = tk.Menu(root, tearoff=False)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="隐藏到托盘", command=self.minimize_to_background)
        file_menu.add_command(label="退出阅读器", command=self.close)
        menu.add_cascade(label="文件", menu=file_menu)
        themes = tk.Menu(menu, tearoff=False)
        themes.add_command(label="阅读模式", command=lambda: self.select_screen_mode(False))
        themes.add_command(label="全屏主题", command=lambda: self.select_screen_mode(True))
        themes.add_command(label="刷新本地主题", command=self.reload_themes)
        themes.add_command(label="读取 SD 卡视频", command=self.read_card_themes)
        themes.add_command(label="重新检测 SD 卡", command=self.retry_sd)
        menu.add_cascade(label="显示", menu=themes)
        root.configure(menu=menu)
        root.protocol("WM_DELETE_WINDOW", self.minimize_to_background)
        self.desktop = DesktopControls(root, self.show_window, self.close, self.desktop_key)
        self.start_hotkeys()
        self.startup_retries = 0

    def open_dialog(self, _event=None):
        filename = filedialog.askopenfilename(filetypes=[("TXT 小说", "*.txt"), ("所有文件", "*.*")])
        if filename:
            try:
                self.open_book(Path(filename))
            except (OSError, ValueError) as exc:
                messagebox.showerror("无法打开小说", str(exc))

    def refresh_theme(self):
        if self.closing:
            return
        if self.autosend:
            self.compose(only_if_changed=True)
        if self.fullscreen:
            delay = 125 if self.full_player.video else 350
            if self.full_player.key and self.full_player.key[0][0] == "sd":
                delay = 700
        else:
            delay = 375 if self.player.active else round(1000 / theme_panel.FPS)
        self.root.after(delay if self.autosend else 650, self.refresh_theme)

    def export_page(self):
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
            self.open_book(self.path, start_display=False)

    def open_book(self, path, start_display=True):
        path = path.resolve()
        choice = self.text_encoding.get()
        encoding = {"UTF-8": "utf-8-sig", "GB18030": "gb18030", "UTF-16": "utf-16"}.get(choice)
        if encoding is None:
            encoding = encoding_for(path)
        metadata = path.stat()
        signature = [metadata.st_size, metadata.st_mtime_ns]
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
        self.start_chapter_scan(path, encoding, tuple(signature))
        self.root.focus_set()
        if start_display:
            self.fullscreen = False
        self.refresh()
        if start_display and self.frame is not None:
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
        self.chapter_entry.configure(values=())
        self.chapter_text.set("")
        self.chapter_note.set("正在读取章节…")
        done = queue.SimpleQueue()

        def index_book():
            try:
                result = chapters.scan(path, encoding, stop)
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
            self.chapter_note.set("章节读取失败，请检查编码")
            return
        for chapter in result:
            self.chapter_by_number.setdefault(chapter.number, chapter)
            title = chapter.title
            if title in self.chapter_by_title:
                title = f"{title}（位置 {chapter.offset}）"
            self.chapter_by_title[title] = chapter
        self.chapter_entry.configure(values=tuple(self.chapter_by_title))
        self.chapter_note.set(f"{len(result)} 章" if result else "未识别到数字章名")

    def focus_chapter(self, _event=None):
        self.chapter_entry.focus_set()
        self.chapter_entry.selection_range(0, "end")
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

    def desktop_key(self, action):
        if self.closing:
            return
        if action == hotkeys.SWITCH:
            self.switch_theme()
        elif not self.fullscreen and self.path:
            if action == hotkeys.PREVIOUS:
                self.previous()
            elif action == hotkeys.NEXT:
                self.next()

    def edit_hotkeys(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("全局翻页快捷键")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        panel = ttk.Frame(dialog, padding=16)
        panel.pack()
        keys = [tk.StringVar(value=value) for value in self.hotkey_pair]
        for row, (label, value) in enumerate(zip(("向前翻页", "向后翻页", "切换显示模式"), keys)):
            ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", pady=4)
            ttk.Entry(panel, textvariable=value, width=20).grid(row=row, column=1, padx=10)
        feedback = tk.StringVar(value="翻页键仅在阅读模式占用。可输入方向键、PgUp、F9 或 Alt+J。")
        ttk.Label(panel, textvariable=feedback, wraplength=275).grid(row=3, columnspan=2, sticky="w", pady=6)

        def save(_event=None):
            updated = tuple(value.get().strip() for value in keys)
            try:
                bindings = self.parse_hotkeys(updated)
            except (TypeError, ValueError) as error:
                feedback.set(str(error))
                return
            if not self.desktop.set_keys(self.active_hotkeys(bindings)):
                feedback.set("新快捷键被占用，请换一个。")
                return
            self.hotkey_pair = updated
            self.cancel_hotkey_retry()
            self.hotkey_error = ""
            self.save_progress()
            dialog.destroy()

        ttk.Button(panel, text="保存", command=save).grid(row=4, column=1, sticky="e")
        dialog.bind("<Return>", save)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.grab_set()

    def key_previous(self, event):
        if event.widget is not self.chapter_entry:
            self.previous()
            return "break"

    def key_next(self, event):
        if event.widget is not self.chapter_entry:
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
                _, offsets = read_lines(self.path, self.encoding, anchor, self.layout_size,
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
            lines, offsets = read_lines(self.path, self.encoding, self.history[-1], self.layout_size,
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
        if selection.startswith(CARD_PREFIX):
            return "sd", selection[len(CARD_PREFIX):]
        if selection in self.local_themes:
            return "file", self.local_themes[selection]
        return None

    def update_theme_choices(self):
        choices = (DEFAULT_THEME, *self.local_themes, *self.card_themes)
        selection = self.full_theme.get()
        if selection.startswith(CARD_PREFIX) and selection not in choices:
            choices += (selection,)
        self.theme_choice.configure(values=choices)
        self.update_theme_flip_button()

    def update_theme_flip_button(self):
        if self.full_theme.get().startswith(CARD_PREFIX):
            self.theme_flip_button.state(["disabled"])
        else:
            self.theme_flip_button.state(["!disabled"])

    def output_flip(self):
        return self.theme_flip.get() if self.fullscreen else self.flip.get()

    def apply_theme_flip(self):
        self.save_progress()
        if self.fullscreen:
            self.select_screen_mode(True)

    def select_full_theme(self, _event=None):
        self.update_theme_flip_button()
        self.image = self.thumb = None
        self.preview.configure(image="")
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

    def read_card_themes(self):
        if self.card_job is not None:
            return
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
            self.note.set(str(error))
            return
        self.update_theme_choices()
        messagebox.showinfo("SD 卡视频", f"已找到 {len(self.card_themes)} 个视频。请在全屏主题下拉列表选择。")

    def draw_preview(self, image):
        self.image = image
        self.thumb = ImageTk.PhotoImage(image.resize((610, 152), Image.Resampling.LANCZOS))
        self.preview.configure(image=self.thumb)
        self.preview_due = time.monotonic() + 1.0

    def compose(self, only_if_changed=False):
        if not self.fullscreen and not self.path:
            return
        if only_if_changed and self.future is not None and not self.future.done():
            return
        now = time.monotonic()
        if self.sensors is None:
            self.sensors = Sensors(theme_panel.CpuLoad())
        if now >= self.sensor_due:
            self.dial_shown = self.sensors.sample(full=self.fullscreen)
            self.sensor_due = now + (1.0 if self.fullscreen else 1.8)
        side, flip = self.side.get(), self.output_flip()
        visible = self.root.state() not in ("iconic", "withdrawn")
        source = self.theme_source() if self.fullscreen else None
        if source:
            self.frame = ScreenOutput((self.dial_shown,), True, flip, None, b"", source,
                                      visible and now >= self.preview_due)
            if self.autosend:
                self.queue_frame()
            return
        variant = sd_theme.FULL if self.fullscreen else sd_theme.READ_RIGHT if side == "右侧" else sd_theme.READ_LEFT
        asset = sd_theme.native_clip(variant, flip)
        values = (tuple(self.lines), int(self.size.get()), self.palette.get(), side,
                  self.dial_shown, int(now * theme_panel.FPS))
        if visible and (not only_if_changed or now >= self.preview_due):
            self.draw_preview(render(*values, fullscreen=self.fullscreen))
        overlay = b"" if self.fullscreen else encode_overlay(render(*values, overlay=True), flip)
        self.frame = ScreenOutput(values, self.fullscreen, flip, asset, overlay)
        if self.autosend:
            self.queue_frame()

    def toggle_output(self):
        if self.autosend:
            self.switch_theme()
        else:
            self.select_screen_mode(self.fullscreen or not self.path)

    def switch_theme(self):
        if not self.path and self.fullscreen:
            self.show_window()
            self.open_dialog()
            return
        self.select_screen_mode(not self.fullscreen)

    def select_screen_mode(self, fullscreen):
        if not fullscreen and not self.path:
            self.note.set("请先打开一个 TXT 文件。")
            return
        if fullscreen != self.fullscreen:
            self.sensor_due = 0
        self.fullscreen = fullscreen
        self.autosend = True
        self.start_hotkeys()
        self.link_button.configure(text="返回阅读" if fullscreen else "全屏主题")
        self.note.set(self.hotkey_error or ("正在切换到全屏主题…" if fullscreen else "正在切换到阅读模式…"))
        mode = "fullscreen" if fullscreen else "reading"
        if self.screen_mode != mode:
            self.screen_mode = mode
            self.save_progress()
        self.compose()

    def retry_sd(self):
        if self.closing:
            return
        if self.future is not None and not self.future.done():
            self.root.after(80, self.retry_sd)
            return
        self.player.retry()
        self.full_player.reset()
        self.select_screen_mode(self.fullscreen or not self.path)

    def send_current_frame(self, frame):
        if frame.source:
            output = self.full_player.present(frame.source, frame.flip, frame.values[0],
                                              theme_panel.cpu_name(), preview=frame.preview)
            self.took_screen = True
            return output
        if self.full_player.key is not None:
            self.full_player.reset()
        if frame.fullscreen:
            self.player.suspend()
            image = render(*frame.values, fullscreen=True)
            display_image(encode_live_frame(image, frame.flip))
            self.took_screen = True
            return Playback("实时数据 · 电脑合成")
        if self.player.activate(frame.asset):
            display_image(frame.overlay)
            self.took_screen = True
            return True
        self.player.suspend()
        image = render(*frame.values, fullscreen=frame.fullscreen)
        display_image(encode_png(image, frame.flip))
        self.took_screen = True
        return False

    def queue_frame(self):
        self.pending = self.frame
        if self.future is None:
            self.start_send()

    def start_send(self):
        frame, self.pending = self.pending, None
        self.future = self.executor.submit(self.send_current_frame, frame)
        self.root.after(35, self.check_send)

    def check_send(self):
        if self.closing or self.future is None:
            return
        if not self.future.done():
            self.root.after(35, self.check_send)
            return
        output = self.future
        error = output.exception()
        self.future = None
        result = output.result() if error is None else None
        if (isinstance(result, Playback) and result.preview is not None and self.fullscreen
                and self.theme_source() and self.pending is None
                and self.root.state() not in ("iconic", "withdrawn")):
            self.draw_preview(result.preview)
        if self.autosend and error:
            self.autosend = False
            self.pending = None
            self.link_button.configure(text="开启小屏显示")
            self.note.set(str(error))
            if self.startup_retries:
                self.startup_retries -= 1
                self.root.after(3400, self.retry_sd)
        elif self.autosend and self.pending is not None:
            self.start_send()
        elif self.autosend:
            self.startup_retries = 0
            medium = result.status if isinstance(result, Playback) else "SD 卡动画" if result else "电脑本地动画"
            if self.fullscreen:
                self.note.set(self.hotkey_error or f"全屏 · {self.full_theme.get()} · {medium}。")
            else:
                self.note.set(self.hotkey_error or f"{medium}。↑ / ↓ 按行滚动，End 切换显示，Ctrl+G 跳章。")

    def save_progress(self):
        self.state["_preferences"] = {
            "palette": self.palette.get(), "hotkeys_v2": self.hotkey_pair,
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
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.compose()

    def minimize_to_background(self):
        if self.closing:
            return
        self.save_progress()
        if self.desktop.in_tray:
            self.root.withdraw()
        else:
            self.root.iconify()
        self.preview.configure(image="")
        self.thumb = self.image = None
        theme_panel.animation.cache_clear()

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.autosend = False
        self.cancel_hotkey_retry()
        self.desktop.close()
        self.chapter_cancel.set()
        self.save_progress()
        if self.sensors:
            self.sensors.close()
        self.pending = None
        self.executor.shutdown(wait=True, cancel_futures=True)
        if self.took_screen:
            try:
                source = self.theme_source()
                flip = self.theme_flip.get()
                if source:
                    self.full_player.leave_playing(source, flip, self.dial_shown, theme_panel.cpu_name())
                else:
                    asset = sd_theme.native_clip(sd_theme.FULL, flip)
                    if not self.player.leave_playing(asset):
                        self.player.suspend()
                        display_image(encode_png(render([], 32, fullscreen=True), flip))
            except (OSError, ValueError):
                pass
        self.full_player.reset()
        self.root.destroy()

if __name__ == "__main__":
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
                    reader.open_book(path, start_display=not tray_start)
                except (OSError, ValueError) as exc:
                    if not tray_start:
                        messagebox.showerror("无法打开小说", str(exc))
            if tray_start:
                reader.startup_retries = 5
                reader.select_screen_mode(reader.screen_mode != "reading" or not reader.path)
                if not reader.desktop.in_tray:
                    window.iconify()
            window.mainloop()
        finally:
            close_handle(instance)
