"""Playback of identified H.264 theme files from the TURZX microSD card."""

from hashlib import sha256
from pathlib import Path
import re
import struct
import time

from turzx_usb import DeviceUnavailable, _transfer, clear_display, display_image

VIDEO_DIR = "/tmp/sdcard/mmcblk0p1/video/"
CHUNK_SIZE = 202752
OK = 0xC8
ASSET_DIR = Path(__file__).with_name("sd_themes")
FULL = "full"
READ_LEFT = "read-left"
READ_RIGHT = "read-right"

def owned_path(filename):
    if not re.fullmatch(r"reader-[a-z0-9-]{1,65}\.h264", filename):
        raise ValueError("无效的阅读器动画文件名。")
    return VIDEO_DIR + filename

def video_path(filename):
    if (not filename.lower().endswith(".h264") or len(filename.encode("utf-8")) > 200
            or any(character in filename for character in '/\\:' )
            or any(ord(character) < 32 for character in filename)):
        raise ValueError("小屏 SD 卡视频文件名无效。")
    return VIDEO_DIR + filename


def list_videos():
    if not storage()[0]:
        raise OSError("小屏没有可用的 SD 卡。")
    received = bytearray()
    for _ in range(36):
        reply = _transfer(99, arguments=path_arguments(VIDEO_DIR), raw_reply=True)
        if reply:
            received.extend(reply)
        elif received:
            break
    _, marker, names = received.decode("utf-8", errors="replace").partition("file:")
    if not marker:
        return ()
    found = set()
    for name in names.split("/"):
        filename = name.strip()
        if not filename or "\ufffd" in filename:
            continue
        try:
            video_path(filename)
        except ValueError:
            continue
        found.add(filename)
    return tuple(sorted(found, key=str.casefold))


def path_arguments(path):
    name = path.encode("utf-8")
    return struct.pack(">II", len(name), 0) + name

def request(command, payload=b"", *, arguments=None, status=1, minimum=2):
    reply = _transfer(command, payload, arguments=arguments)
    if len(reply) < max(minimum, (status + 1) if status is not None else 0):
        raise OSError(f"小屏返回的数据不完整（命令 {command}）。")
    if status is not None and reply[status] != OK:
        raise OSError(f"小屏没有接受操作（命令 {command}，状态 {reply[status]}）。")
    return reply

def storage():
    reply = request(100, status=None, minimum=20)
    total, used, free = struct.unpack_from("<III", reply, 8)
    return total * 1024, used * 1024, free * 1024

def remote_size(path):
    reply = request(98, arguments=path_arguments(path), minimum=12)
    return struct.unpack_from("<I", reply, 8)[0]

def native_clip(mode, flip):
    if mode not in (FULL, READ_LEFT, READ_RIGHT):
        raise ValueError("未知的屏幕显示模式。")
    return ASSET_DIR / f"{mode}-{'flip' if flip else 'normal'}.h264"

def video_name(asset):
    with asset.open("rb") as file:
        digest = sha256()
        while chunk := file.read(CHUNK_SIZE):
            digest.update(chunk)
    return f"reader-{asset.stem}-{digest.hexdigest()[:14]}.h264"

def ensure_video_folder():
    received = bytearray()
    for _ in range(22):
        response = _transfer(99, arguments=path_arguments(VIDEO_DIR), raw_reply=True)
        received.extend(response)
        if b"nodir-createdone" in received or b"dir:" in received or b"file:" in received:
            return
    # An empty directory can reply only with NUL padding. The subsequent
    # upload length check verifies whether the file was actually created.

def install(asset, expected=None):
    size = asset.stat().st_size
    if not 0 < size < 24_000_000:
        raise OSError("用于 SD 卡播放的视频大小不在支持范围内。")
    name = expected or video_name(asset)
    path = owned_path(name)
    if remote_size(path) == size:
        return name
    capacity, _, free = storage()
    if not capacity or free < size + 128 * 1024:
        raise OSError("小屏的 SD 卡不可用，或存储空间不足。")
    ensure_video_folder()
    request(38, arguments=path_arguments(path), status=8, minimum=9)
    try:
        with asset.open("rb") as file:
            sent = 0
            while chunk := file.read(CHUNK_SIZE):
                sent += len(chunk)
                header = struct.pack(">IIB", len(chunk), len(chunk), int(sent == size))
                request(39, chunk, arguments=header)
    except DeviceUnavailable:
        raise
    except OSError as error:
        raise OSError("SD 卡动画写入未完成。再次启用时可重试。") from error
    if remote_size(path) != size:
        raise OSError("SD 卡动画长度核验失败。")
    return name

def playback_flag():
    return request(112, status=None, minimum=9)[8]

def stop():
    request(111)
    for _ in range(12):
        if playback_flag() == 0:
            return
        time.sleep(.06)
    raise OSError("小屏未能及时停止前一段动画。")

def play(name):
    path = video_path(name)
    if remote_size(path) == 0:
        raise OSError("SD 卡上找不到对应动画。")
    stop()
    request(123, status=None)
    clear_display()
    request(110, arguments=path_arguments(path))
    for _ in range(10):
        if playback_flag():
            return
        time.sleep(.08)
    raise OSError("小屏未报告已进入 SD 卡播放状态。")



class SdPlaybackStopped(OSError):
    """The device accepted an overlay but stopped local playback."""


class VideoStream:
    """Send compressed video to the panel decoder without decoding it on the PC."""

    def __init__(self, asset, fps):
        self.file = asset.open("rb")
        try:
            if not self.file.read(4).startswith((b"\0\0\1", b"\0\0\0\1")):
                raise ValueError("动画不是小屏可读的 H.264 格式。")
            self.file.seek(0)
            request(123, status=None)
            request(52, status=None)
            request(15, arguments=bytes([fps]), status=None)
            limit = struct.unpack_from(">I", request(17, status=None, minimum=12), 8)[0]
            if limit > 4 * 1024 * 1024:
                raise ValueError("小屏返回了无效的视频块大小。")
            self.block = min(limit or CHUNK_SIZE, CHUNK_SIZE)
            self.size = asset.stat().st_size
            self.position = 0
        except (OSError, ValueError):
            self.file.close()
            raise

    def pump(self):
        depth = request(122, status=None, minimum=9)[8]
        if depth > 2:
            return 250
        for _ in range(2 if depth == 0 else 1):
            payload = self.file.read(self.block)
            if not payload:
                raise OSError("本地动画文件已改变。")
            self.position += len(payload)
            final = self.position >= self.size
            # 固件 0029 对 121 写入的应答有两种形状：零长度包，或以 0x79 0xC8
            # 开头的非空包。二者均视为成功，应答内容不校验（raw_reply=True）。
            _transfer(121, payload, arguments=struct.pack(">IB", len(payload), final), raw_reply=True)
            if final:
                self.file.seek(0)
                self.position = 0
        return 125

    def close(self):
        self.file.close()


class Player:
    """Keeps either a device-local video or a compressed USB stream active."""

    def __init__(self):
        self.stream = None
        self.sd_overlay_rejected = False
        self.retry()

    def activate(self, asset):
        if self.active == asset:
            return True
        if asset in self.failures:
            return False
        self.suspend()
        try:
            if isinstance(asset, str):
                name = asset
            else:
                name = self.names.get(asset)
                if name is None:
                    if not storage()[0]:
                        raise OSError("小屏没有可用的 SD 卡。")
                    name = self.names[asset] = install(asset)
            play(name)
        except DeviceUnavailable:
            raise
        except (OSError, ValueError) as error:
            self.failures[asset] = str(error)
            return False
        self.active, self.overlay_key, self.verify_due = asset, None, 0.0
        return True

    def verify(self):
        now = time.monotonic()
        if now >= self.verify_due:
            if not playback_flag():
                raise SdPlaybackStopped("小屏的 SD 卡动画已停止。")
            self.verify_due = now + 5

    def update_overlay(self, key, encode):
        if key != self.overlay_key:
            display_image(encode())
            self.overlay_key = key

    def present(self, asset, key, encode, *, fps=24):
        # 三级回退（由本方法 + 上层 fullscreen_theme.present 共同构成）：
        # 1) SD 卡本地播放 + 实时数据叠加（首选）；
        # 2) SD 不可用/叠加被固件停止 → USB H.264 流由小屏硬解；
        # 3) 本方法返回 None（流也失败）→ 上层回退到电脑合成完整帧
        #    （视频背景/内嵌背景图 + 实时数据，持续刷新逐帧发送）。
        if not self.sd_overlay_rejected and self.activate(asset):
            try:
                first = self.overlay_key is None
                self.update_overlay(key, encode)
                if first:
                    # A successful PNG reply can precede the firmware stopping SD playback.
                    time.sleep(.25)
                self.verify()
                return "SD 卡动画 · 实时数据", 1000
            except DeviceUnavailable:
                raise
            except SdPlaybackStopped:
                self.sd_overlay_rejected = True
                self.suspend()
            except (OSError, ValueError) as error:
                self.failures[asset] = str(error)
                self.suspend()

        if asset in self.stream_failures:
            return None
        try:
            if self.stream_asset != asset:
                self.suspend()
                self.stream = VideoStream(asset, fps)
                self.stream_asset = asset
            self.update_overlay(key, encode)
            delay = self.stream.pump()
            return "小屏硬解动画 · 实时数据", delay
        except DeviceUnavailable:
            raise
        except (OSError, ValueError):
            self.stream_failures.add(asset)
            self.suspend()
            return None

    def leave_playing(self, asset):
        if self.active != asset:
            self.failures.pop(asset, None)
            return self.activate(asset)
        if self.overlay_key is not None or not playback_flag():
            # Clearing the foreground after playback starts can clear the video.
            play(asset if isinstance(asset, str) else self.names[asset])
            self.overlay_key = None
        return True

    def suspend(self):
        if self.stream is not None:
            self.stream.close()
            self.stream = self.stream_asset = None
            request(123, status=None)
        if self.active is not None:
            self.active = None
            stop()
        self.overlay_key = None

    def retry(self):
        if self.stream is not None:
            self.stream.close()
        self.stream = self.stream_asset = self.active = self.overlay_key = None
        self.verify_due = 0.0
        self.names = {}
        self.failures = {}
        self.stream_failures = set()
