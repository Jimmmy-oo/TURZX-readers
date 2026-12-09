"""Compose fullscreen vendor themes on the PC, with optional SD standby."""
from dataclasses import dataclass
import time

import sd_theme
from turzx_usb import display_image
from vendor_theme import LocalVideo, Theme, cache_video


@dataclass(slots=True)
class Playback:
    status: str
    preview: object = None


class FullscreenTheme:
    def __init__(self, directory, reader_player, encode_frame):
        self.directory = directory
        self.reader_player = reader_player
        self.encode_frame = encode_frame
        self.reset()

    def reset(self):
        video = getattr(self, "video", None)
        if video is not None:
            video.close()
        self.key = self.theme = self.standby_file = self.video = self.last_payload = None
        self.status = ""

    def prepare_standby(self, theme, flip):
        # The card holds only the animation and static artwork. It cannot
        # keep playing while live image frames are sent by this firmware.
        for attempt in range(3):
            try:
                capacity = sd_theme.storage()[0]
            except OSError:
                capacity = 0
            if capacity:
                try:
                    return sd_theme.install(cache_video(self.directory, theme, flip))
                except (OSError, ValueError):
                    return None
            if attempt < 2:
                time.sleep(.1)
        return None

    def open(self, key, flip):
        self.reset()
        self.reader_player.suspend()
        kind, source = key
        if kind == "sd":
            sd_theme.play(source)
            self.status = "SD 卡独立视频"
        else:
            self.theme = Theme(source)
            self.status = "实时数据 · 电脑合成"
            self.standby_file = self.prepare_standby(self.theme, flip)
            if self.theme.media:
                try:
                    self.video = LocalVideo(self.directory, self.theme)
                except OSError:
                    self.status += " · 已使用内嵌背景图"
            elif self.theme.missing_media:
                self.status += " · 已使用内嵌背景图"
        self.key = key, flip

    def present(self, key, flip, metrics, cpu_name, preview=False):
        if self.key != (key, flip):
            self.open(key, flip)
        if self.theme is None:
            return Playback(self.status)
        background = None
        if self.video:
            background = self.video.frame()
            if background is None:
                self.video.close()
                self.video = None
                self.status = "实时数据 · 已使用内嵌背景图"
        image = self.theme.render(metrics, cpu_name, background=background, second=int(time.monotonic()))
        data = self.encode_frame(image, flip)
        if data != self.last_payload:
            display_image(data)
            self.last_payload = data
        return Playback(self.status, image if preview else None)

    def leave_playing(self, key, flip, metrics, cpu_name):
        kind, source = key
        try:
            if kind == "sd":
                sd_theme.play(source)
                return
            if self.key == (key, flip):
                theme = self.theme
                name = self.standby_file
            else:
                theme = Theme(source)
                name = self.prepare_standby(theme, flip)
            if name:
                sd_theme.play(name)
            else:
                display_image(self.encode_frame(theme.render(metrics, cpu_name), flip))
        finally:
            self.reset()
