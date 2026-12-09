"""Playback of identified H.264 theme files from the TURZX microSD card."""

from hashlib import sha256
from pathlib import Path
import re
import struct
import time

from turzx_usb import _transfer, clear_display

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
        part = reply.rstrip(b"\0")
        if part:
            received.extend(part)
        elif received:
            break
        else:
            time.sleep(.04)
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
        received.extend(response.replace(b"\0", b""))
        if b"nodir-createdone" in received or b"dir:" in received or b"file:" in received:
            return
        time.sleep(.03)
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
    clear_display()
    request(110, arguments=path_arguments(path))
    for _ in range(10):
        if playback_flag():
            return
        time.sleep(.08)
    raise OSError("小屏未报告已进入 SD 卡播放状态。")



class Player:
    """Serially switches the screen's stored video and keeps the active clip identity."""

    def __init__(self):
        self.active = None
        self.names = {}
        self.failures = {}

    def activate(self, asset):
        if self.active == asset:
            return True
        if asset in self.failures:
            return False
        self.active = None
        try:
            name = self.names.get(asset) or install(asset)
            self.names[asset] = name
            play(name)
        except (OSError, ValueError) as error:
            self.failures[asset] = str(error)
            try:
                stop()
            except OSError:
                pass
            return False
        self.active = asset
        return True

    def leave_playing(self, asset):
        if not self.activate(asset):
            return False
        # Clear old telemetry before, not after, starting the autonomous loop.
        # A fully transparent 102 frame after playback starts is treated as clear.
        play(self.names[asset])
        return True

    def suspend(self):
        if self.active is not None:
            stop()
            self.active = None

    def retry(self):
        self.active = None
        self.names.clear()
        self.failures.clear()
