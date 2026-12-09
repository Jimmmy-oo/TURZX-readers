"""Choose an SD-backed or a local stream for a fullscreen vendor theme."""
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
        self.key = self.theme = self.card_file = self.video = self.last_image = None
        self.last_payload = None
        self.background = None
        self.status = ""

    def reset(self):
        if self.video is not None:
            self.video.close()
        self.key = self.theme = self.card_file = self.video = self.last_image = None
        self.last_payload = None
        self.background = None
        self.status = ""

    def open(self, key, flip, local=False):
        self.reset()
        self.reader_player.suspend()
        kind, source = key
        capacity = 0
        for attempt in range(3):
            try:
                capacity = sd_theme.storage()[0]
            except OSError:
                pass
            if capacity:
                break
            if attempt < 2:
                time.sleep(.10)
        if kind == "sd":
            # A successful file query is independent proof the card is mounted.
            # Some firmware briefly returns no capacity after listing a folder.
            sd_theme.play(source)
            self.card_file = source
            self.status = "SD 卡视频 · 使用文件自带方向"
        else:
            self.theme = Theme(source)
            if capacity and not local:
                try:
                    legacy = self.theme.media
                    if legacy and legacy.suffix.lower() != ".h264":
                        legacy = legacy.with_name(legacy.name + ".h264")
                    if (not flip and legacy and legacy.is_file() and not self.theme.decoration().getbbox()
                            and sd_theme.remote_size(sd_theme.video_path(legacy.name)) == legacy.stat().st_size):
                        name = legacy.name
                    else:
                        asset = cache_video(self.directory, self.theme, flip)
                        name = sd_theme.install(asset)
                    sd_theme.play(name)
                    self.card_file = name
                except (OSError, ValueError):
                    pass
            if self.card_file:
                self.status = "SD 卡动画" if self.theme.media else "SD 卡背景"
                self.status += " · 静态仪表装饰"
            else:
                # A previously selected SD clip can still be running after the mode changed.
                if capacity:
                    try:
                        sd_theme.stop()
                    except OSError:
                        pass
                self.status = "电脑本地画面"
                if self.theme.media:
                    try:
                        self.video = LocalVideo(self.directory, self.theme)
                        self.status = "电脑本地动画"
                    except OSError:
                        self.status += " · 视频解码不可用"
            if self.theme.missing_media:
                self.status += " · 已使用内嵌背景图"
        self.key = key, flip, local

    def present(self, key, flip, metrics, cpu_name, preview=False, local=False):
        local = local and key[0] == "file"
        if self.key != (key, flip, local):
            self.open(key, flip, local)
        if self.theme is None:
            return Playback(self.status)
        second = int(time.monotonic())
        if self.card_file:
            # PNG command 102 stops stored playback on the 8.8-inch firmware.
            if preview:
                self.last_image = self.theme.poster_frame()
        else:
            if self.video:
                self.background = self.video.frame()
                if self.background is None:
                    self.video.close()
                    self.video = None
                    self.status = "电脑本地画面 · 已使用内嵌背景图"
            self.last_image = self.theme.render(metrics, cpu_name, background=self.background, second=second)
            data = self.encode_frame(self.last_image, flip)
            if data != self.last_payload:
                display_image(data)
                self.last_payload = data
        return Playback(self.status, self.last_image if preview else None)

    def leave_playing(self, key, flip, metrics, cpu_name):
        if self.key != (key, flip, False):
            self.open(key, flip)
        if self.card_file:
            sd_theme.play(self.card_file)
        elif self.theme:
            image = self.theme.render(metrics, cpu_name)
            display_image(self.encode_frame(image, flip))
        self.reset()
