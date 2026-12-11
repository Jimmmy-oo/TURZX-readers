"""Display fullscreen themes with SD animation and a live foreground."""
from dataclasses import dataclass
import time

from PIL import Image

import sd_theme
import theme_panel
from turzx_usb import DeviceUnavailable, display_image
from vendor_theme import LANDSCAPE, LocalVideo, Theme, cache_video


@dataclass(slots=True)
class Playback:
    status: str
    preview: object = None
    interval: int = 1000


class FullscreenTheme:
    def __init__(self, directory, player, encode_frame, encode_overlay):
        self.directory = directory
        self.player = player
        self.encode_frame = encode_frame
        self.encode_overlay = encode_overlay
        self.reset()

    def reset(self):
        video = getattr(self, "video", None)
        if video is not None:
            video.close()
        self.key = self.theme = self.asset = self.video = self.last_key = None
        self.local_started = False

    def background_asset(self, theme, flip):
        try:
            return cache_video(self.directory, theme, flip)
        except (OSError, ValueError):
            return None

    def open(self, key, flip):
        self.reset()
        kind, source = key
        if kind == "sd":
            self.asset = source
        elif kind == "file":
            self.theme = Theme(source)
            self.asset = self.background_asset(self.theme, flip)
        else:
            self.asset = sd_theme.native_clip(sd_theme.FULL, flip)
        self.key = key, flip

    def image(self, metrics, frame, *, overlay=False, background=None, second=None):
        if self.theme is not None:
            return self.theme.render(metrics, theme_panel.cpu_name(), background=background,
                                     overlay=overlay, second=second)
        mode = "RGBA" if overlay else "RGB"
        image = Image.new(mode, LANDSCAPE)
        theme_panel.draw_dial(image, 0, LANDSCAPE[0], metrics, frame, background=not overlay)
        return image

    def present(self, key, flip, metrics, frame, preview=False):
        if self.key != (key, flip):
            self.open(key, flip)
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

        second = int(time.monotonic())
        fps = 24 if self.theme is None else 20 if self.theme.media else 6
        if self.asset is not None:
            native = self.player.present(
                self.asset, metrics,
                lambda: self.encode_overlay(self.image(metrics, None, overlay=True, second=second), flip),
                fps=fps,
            )
            if native:
                image = self.image(metrics, 0, second=second) if preview else None
                return Playback(native[0], image, native[1])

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
        frame_key = (metrics, frame) if self.theme is None or background is not None else (metrics, second)
        image = None
        if preview or frame_key != self.last_key:
            image = self.image(metrics, frame, background=background, second=second)
            if frame_key != self.last_key:
                display_image(self.encode_frame(image, flip))
                self.last_key = frame_key
        status = "实时数据 · 电脑合成"
        if self.theme is not None and self.video is None and (self.theme.media or self.theme.missing_media):
            status += " · 内嵌背景图"
        delay = 125 if self.video else 167 if self.theme is None else 1000
        return Playback(status, image if preview else None, delay)

    def leave_playing(self, key, flip, metrics):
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
