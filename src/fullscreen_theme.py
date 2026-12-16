"""Display fullscreen themes with SD animation and a live foreground."""
from dataclasses import dataclass
import time

from PIL import Image

from lx_lyrics import Lyrics
import sd_theme
from overlay_layers import Layers
import theme_panel
from music_panel import banner
from turzx_usb import DeviceUnavailable, display_image
from vendor_theme import LANDSCAPE, LocalVideo, Theme, cache_video


@dataclass(slots=True)
class Playback:
    status: str
    preview: object = None
    interval: int = 1000


class FullscreenTheme:
    def __init__(self, directory, player, encode_frame, encode_overlay):
        self.lyrics = Lyrics()
        self.layers = Layers()
        self.directory = directory
        self.player = player
        self.encode_frame = encode_frame
        self.encode_overlay = encode_overlay
        self.reset()

    def reset(self):
        self.layers.clear()
        video = getattr(self, "video", None)
        if video is not None:
            video.close()
        self.key = self.theme = self.asset = self.video = self.last_key = None
        self.local_started = False
        self.last_digest = None
        self.notice = ""
        self.caption = None

    def background_asset(self, theme, flip):
        try:
            return cache_video(self.directory, theme, flip)
        except (OSError, ValueError):
            return None

    def open(self, key, flip):
        self.reset()
        kind, source = key
        if kind == "sd" or (kind == "loop" and source is not None):
            self.asset = source
        elif kind == "file":
            self.theme = Theme(source)
            self.asset = self.background_asset(self.theme, flip) if self.theme.media else None
        else:
            self.asset = sd_theme.native_clip(sd_theme.FULL, flip)
        self.key = key, flip

    def image(self, metrics, frame, *, overlay=False, background=None, second=None):
        if self.theme is not None:
            image = self.theme.render(metrics,theme_panel.cpu_name(),background=background,
                                      overlay=overlay,second=second)
            return banner(image,self.notice)
        mode = "RGBA" if overlay else "RGB"
        image = Image.new(mode, LANDSCAPE)
        theme_panel.draw_dial(image, 0, LANDSCAPE[0], metrics, frame, background=not overlay, lyrics=self.caption)
        return banner(image, self.notice)

    def present(self, key, flip, metrics, frame, preview=False, lyrics=False, notice="",ai_pair=None,delta=None):
        if self.key != (key, flip):
            self.open(key, flip)
        if key[0]=="loop":
            state,delay=self.player.standalone(self.asset)
            return Playback(state,interval=delay)
        if key[0] == "sd":
            if not self.player.activate(self.asset):
                raise OSError(self.player.failures[self.asset])
            try:
                self.player.verify()
            except DeviceUnavailable:
                raise
            except OSError:
                self.player.suspend()
                if not self.player.activate(self.asset):
                    raise OSError(self.player.failures[self.asset])
            return Playback("SD 卡独立视频", interval=5000)

        self.notice = notice if key[0]=="builtin" else ("    ·    ".join(ai_pair[:2]) if ai_pair else "")
        self.caption = (ai_pair or (self.lyrics.current() if lyrics else None)) if key[0]=="builtin" else None
        second = int(time.monotonic())
        fps = 32 if self.theme is None or self.theme.media else 6
        if self.asset is not None:
            def overlay():
                def original():
                    return self.encode_overlay(self.image(metrics, None, overlay=True, second=second), flip)
                if self.theme is not None:
                    return original()
                return self.layers.encode(metrics, flip, self.caption, self.notice, original,
                                          static_caption=bool(ai_pair))

            native = self.player.present(
                self.asset, (metrics, self.caption, self.notice) if self.theme is None else (metrics,self.notice,second),
                overlay,
                fps=fps,delta=delta,
            )
            if native:
                image = self.image(metrics, 0, second=second) if preview else None
                # The 32 FPS background has its own worker. Legacy streams still
                # need pump() calls at their requested interval to avoid stalls.
                delay = 1000 if isinstance(self.player.stream, sd_theme.PacedStream) else native[1]
                return Playback(native[0], image, min(delay, 125) if self.caption and not ai_pair else delay)

        self.player.suspend()
        if not self.local_started:
            self.local_started = True
            if self.theme is not None and self.theme.media:
                try:
                    self.video = LocalVideo(self.directory, self.theme)
                except OSError:
                    pass
        background = self.video.frame() if self.video is not None else None
        if background is None and self.video is not None:
            self.video.close()
            self.video = None
        frame_key = (metrics, frame, self.caption, self.notice) if self.theme is None or background is not None else (metrics, second)
        image = None
        frame_key = frame_key,self.notice
        if preview or frame_key != self.last_key:
            image = self.image(metrics, frame, background=background, second=second)
            if frame_key != self.last_key:
                from hashlib import sha256
                payload=self.encode_frame(image,flip)
                digest=sha256(payload).digest()
                if digest!=self.last_digest:
                    display_image(payload)
                    self.last_digest=digest
                self.last_key = frame_key
        status = "实时数据 · 电脑合成"
        if self.theme is not None and self.video is None and (self.theme.media or self.theme.missing_media):
            status += " · 内嵌背景图"
        delay = 125 if self.video else 167 if self.theme is None else 1000
        return Playback(status, image if preview else None, 125 if self.caption and not ai_pair else delay)

    def leave_playing(self, key, flip, metrics):
        self.caption = None
        self.notice = ""
        try:
            if self.key != (key, flip):
                self.open(key, flip)
            if self.asset is not None and self.player.leave_playing(self.asset):
                return
            self.player.suspend()
            if key[0] != "sd":
                display_image(self.encode_frame(self.image(metrics, 0), flip))
        finally:
            self.reset()
