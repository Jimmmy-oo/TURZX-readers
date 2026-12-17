"""Playback of identified H.264 theme files from the TURZX microSD card."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
import struct
import time
import threading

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
        filename = name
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

def smooth(asset):
    if isinstance(asset,Path) and asset.parent==ASSET_DIR:
        candidate=ASSET_DIR/"smooth"/asset.name
        if candidate.is_file():
            return candidate
    return asset


def video_name(asset):
    stamp = asset.stat()
    return _video_name(asset, stamp.st_size, stamp.st_mtime_ns, stamp.st_dev,
                       stamp.st_ino, stamp.st_ctime_ns)


@lru_cache(maxsize=32)
def _video_name(asset, size, mtime, device, inode, created):
    # Only the two large local aquarium clips get persistent fingerprints.
    # SD contents are never cached here. install() still checks the panel.
    cache = None
    if (asset.parent.name == "standby" and inode and
            asset.name in ("ocean-flip.h264", "ocean-normal.h264")):
        cache = asset.parent.parent / ".theme-cache" / (asset.name + ".sha256")
        prefix = f"v1 {device} {inode} {created} {size} {mtime} "
        try:
            with cache.open("r", encoding="ascii") as source:
                entry = source.read(257)
            if entry.startswith(prefix) and re.fullmatch("[a-f0-9]{64}", entry[len(prefix):]):
                return f"reader-{asset.stem}-{entry[len(prefix):][:14]}.h264"
        except (OSError, UnicodeError):
            pass
    with asset.open("rb") as file:
        digest = sha256()
        while chunk := file.read(CHUNK_SIZE):
            digest.update(chunk)
    value = digest.hexdigest()
    if cache is not None:
        try:
            cache.parent.mkdir(exist_ok=True)
            cache.write_text(prefix + value, encoding="ascii")
        except OSError:
            pass  # Read-only installations can still use the in-memory cache.
    return f"reader-{asset.stem}-{value[:14]}.h264"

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
    def blocks():
        with asset.open("rb") as file:
            while chunk:=file.read(CHUNK_SIZE):
                yield chunk
    size=asset.stat().st_size
    if not 0 < size < 24_000_000:
        raise OSError("用于 SD 卡播放的视频大小不在支持范围内。")
    return upload(expected or video_name(asset),size,blocks)


def install_turn(clip):
    """Explicit export only. Do not save personal artwork during normal playback."""
    if not clip.done or clip.error or not 0<clip.st_size<=10*1024**2:
        raise ValueError("唱片还未生成完毕")
    if not storage()[0]:
        raise OSError("小屏没有可用的 SD 卡。")
    digest=sha256()
    for frame in clip.frames:
        digest.update(frame)
    def blocks():
        buf=bytearray()
        for frame in clip.frames:
            buf.extend(frame)
            while len(buf)>=CHUNK_SIZE:
                yield bytes(buf[:CHUNK_SIZE])
                del buf[:CHUNK_SIZE]
        if buf:
            yield bytes(buf)
    return upload("reader-vinyl-"+digest.hexdigest()[:14]+".h264",clip.st_size,blocks)


def upload(name,size,blocks):
    path = owned_path(name)
    if remote_size(path) == size:
        return name
    capacity, _, free = storage()
    if not capacity or free < size + 128 * 1024:
        raise OSError("小屏的 SD 卡不可用，或存储空间不足。")
    ensure_video_folder()
    request(38, arguments=path_arguments(path), status=8, minimum=9)
    try:
        sent = 0
        for chunk in blocks():
            sent += len(chunk)
            if sent>size or not 0<len(chunk)<=CHUNK_SIZE:
                raise OSError("动画文件发生变化")
            header = struct.pack(">IIB", len(chunk), len(chunk), int(sent == size))
            request(39, chunk, arguments=header)
        if sent!=size:
            raise OSError("动画长度错误")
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



class PacedStream(VideoStream):
    """Timed playback of an offline-encoded Annex B loop, no decoder on the host."""
    AUD = b"\0\0\0\1\x09"
    GROUP = 4

    def next_deadline(self, due, count, now):
        # Recover at most one delayed group. Check device depth before catching up.
        return max(due + count/self.fps, now - self.GROUP/self.fps)

    def __init__(self, asset, fps):
        from live_video import units
        self.fps = fps
        self.error = None
        self.rate = 0.
        self.total = 0
        self.check_at = 0
        self.check_interval = 8
        self.group_limit = self.GROUP
        self.stop_event = threading.Event()
        self.worker = None
        super().__init__(asset, fps)
        self.units = units
        # One small compressed loop replaces repeated disk reads. Large third
        # party videos stay streamed. A vinyl Clip already owns its frame list.
        self.cached=None
        if isinstance(asset,Path) and 0<self.size<=768*1024:
            try:
                self.cached=tuple(units(self.file))
                if not self.cached or not all(x.startswith(self.AUD) for x in self.cached):
                    self.cached=None
            except (OSError,ValueError):
                self.file.close()
                raise
            if self.cached is not None:
                self.file.close()
            else:
                self.file.seek(0)

    def run(self):
        clock = time.perf_counter
        origin = due = start = clock()
        count = 0
        try:
            while not self.stop_event.is_set():
                if self.cached is None:
                    self.file.seek(0)
                group = []
                received = False
                for unit in (self.cached or self.units(self.file)):
                    received = True
                    if not unit.startswith(self.AUD):
                        raise ValueError("未找到视频分帧标记")
                    group.append(unit)
                    if len(group) < self.group_limit:
                        continue
                    if not self.deliver(group, due):
                        return
                    now = clock()
                    count += len(group)
                    self.total += len(group)
                    due = self.next_deadline(due, len(group), now)
                    if now-start >= 2:
                        self.rate = (count-len(group) if start==origin else count)/(now-start)
                        count, start = 0, now
                    group.clear()
                if group:
                    if not self.deliver(group, due):
                        return
                    self.total += len(group)
                    count += len(group)
                    due = self.next_deadline(due, len(group), clock())
                if not received:
                    raise ValueError("空视频")
        except Exception as exc:
            # A dead worker must be reported to pump(), not silently stall playback.
            self.error = (exc.with_traceback(None) if isinstance(exc, (OSError, ValueError))
                          else OSError(f"视频线程停止：{exc}"))

    def feedback(self, depth, delayed):
        # Vary burst size and polling, not the video clock. Recheck often
        # under pressure; use frame thresholds even on non-aligned loops.
        if depth >= 3 or delayed:
            self.group_limit = 2
            self.check_interval = 4
        elif depth <= 1:
            self.group_limit = self.GROUP
            self.check_interval = min(32, self.check_interval*2)
        else:
            self.check_interval = 8
        self.check_at = self.total + self.check_interval

    def deliver(self, group, due):
        if self.stop_event.wait(max(0, due-time.perf_counter())):
            return False
        delayed = time.perf_counter()-due > .045
        if self.total >= self.check_at or delayed:
            depth = request(122, status=None, minimum=9)[8]
            peak = depth
            while depth > 3:
                if self.stop_event.wait(.02):
                    return False
                if time.perf_counter()-due > 1.5:
                    raise OSError("小屏视频队列超时")
                depth = request(122, status=None, minimum=9)[8]
            self.feedback(peak, delayed)
        packet = b"".join(group)
        for i in range(0,len(packet),self.block):
            data = packet[i:i+self.block]
            reply = _transfer(121, data, arguments=struct.pack(">IB",len(data),0), raw_reply=True)
            if len(reply)>=2 and reply[0]==121 and reply[1]!=OK:
                raise OSError("小屏拒绝视频")
        return True

    def pump(self):
        if self.error:
            raise self.error
        if self.worker is None:
            self.worker = threading.Thread(target=self.run, name="Theme32", daemon=True)
            self.worker.start()
        return 500

    def close(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join()
        self.cached=None
        self.error=None
        super().close()



class Player:
    """Keeps either a device-local video or a compressed USB stream active."""

    def __init__(self):
        self.stream = None
        self.sd_overlay_rejected = False
        self.delta = None
        self.delta_config = None
        self.delta_failed = set()
        self.adaptive_sd = False
        self.on_install = None
        self.overlay_capable = None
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
                # Revalidate on each activation so an SD swap or local change
                # cannot leave a stale filename in the session cache.
                if not storage()[0]:
                    raise OSError("小屏没有可用的 SD 卡。")
                if isinstance(asset,Path) and asset.name.startswith("import-"):
                    # Private imports can only be written through the explicit export button.
                    name = video_name(asset)
                    if remote_size(owned_path(name)) != asset.stat().st_size:
                        raise OSError("此方向尚未写入 SD 卡。")
                else:
                    name = install(asset)
                if self.on_install is not None:
                    self.on_install(name,asset.stat().st_size)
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
            png = encode()
            digest = sha256(png).digest() if isinstance(png,bytes) else None
            # Compare bytes after rendering, including quantized lyric progress.
            # Invalidate on a stream change and commit only after firmware ACK.
            if self.overlay_key is None or digest is None or digest != self.overlay_digest:
                display_image(png)
                self.overlay_digest = digest
            self.overlay_key = key

    def differential(self, asset, key, encode, config):
        from live_video import DeltaStream
        if self.delta is None or self.stream_asset!=asset or self.delta_config!=config:
            self.suspend()
            root,backend=config
            self.delta=DeltaStream(root,asset,backend,encode())
            self.stream_asset=asset
            self.delta_config=config
            self.overlay_key=key
        elif self.overlay_key!=key:
            self.delta.latest=encode()
            self.overlay_key=key
        delay=self.delta.pump()
        rate=self.delta.video.fps
        return f"H.264 帧间差分 · {config[1]} · "+(f"{rate:.1f} FPS" if rate else "启动中"),delay

    def can_combine(self):
        # 0029 reports stopped immediately after any subsequent PNG update.
        if self.overlay_capable is None:
            from turzx_usb import panel_version
            try:
                version=panel_version()
            except DeviceUnavailable:
                raise
            except OSError:
                return False
            self.overlay_capable=not version.endswith("_0029")
        return self.overlay_capable

    def present(self, asset, key, encode, *, fps=24, delta=None):
        # 差分由编码器直接合成。分层播放时，0029 收到前景会停播 SD 视频。
        # 其他素材的三级回退（由本方法 + 上层 fullscreen_theme.present 共同构成）：
        # 1) SD 卡本地播放 + 实时数据叠加（首选）；
        # 2) SD 不可用/叠加被固件停止 → USB H.264 流由小屏硬解；
        # 3) 本方法返回 None（流也失败）→ 上层回退到电脑合成完整帧
        #    （视频背景/内嵌背景图 + 实时数据，持续刷新逐帧发送）。
        paced = fps == 32
        if paced and asset.parent == ASSET_DIR:
            converted = ASSET_DIR / "smooth" / asset.name
            if converted.is_file():
                asset = converted
            else:
                paced, fps = False, 24
        eligible = paced and isinstance(asset,Path)
        if eligible and delta and (asset,delta) not in self.delta_failed:
            try:
                return self.differential(asset,key,encode,delta)
            except DeviceUnavailable:
                raise
            except (OSError,ValueError):
                self.delta_failed.add((asset,delta))
        if self.delta is not None:
            self.suspend()
        allow_sd = ((not paced and not self.adaptive_sd) or
                    ((eligible or not paced) and self.adaptive_sd and self.can_combine()))
        if allow_sd and not self.sd_overlay_rejected and self.activate(asset):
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
                self.stream = (PacedStream if paced else VideoStream)(asset, fps)
                self.stream_asset = asset
            self.update_overlay(key, encode)
            delay = self.stream.pump()
            if paced:
                rate = self.stream.rate
                label = f"发送 {rate:.1f} FPS" if rate else "32 FPS 启动中"
                if delta and (asset,delta) in self.delta_failed:
                    label += " · 差分已回退"
                return "小屏硬解动画 · " + label, delay
            return "小屏硬解动画 · 实时数据", delay
        except DeviceUnavailable:
            raise
        except (OSError, ValueError):
            self.stream_failures.add(asset)
            self.suspend()
            return None

    def standalone(self,asset):
        asset=smooth(asset)
        if self.active == asset and self.overlay_key is not None:
            self.suspend()
        if self.active == asset:
            try:
                due = self.verify_due
                self.verify()
                # A stable, overlay-free SD loop only needs a slow watchdog.
                return "SD 卡独立动画", 10000 if self.verify_due != due else 5000
            except DeviceUnavailable:
                raise
            except SdPlaybackStopped:
                self.suspend()
        if isinstance(asset,Path) and asset.name.startswith("import-") and self.stream_asset!=asset:
            self.failures.pop(asset,None)
        if self.activate(asset):
            # play() already confirmed playback. Avoid an immediate duplicate.
            self.verify_due = time.monotonic() + 5
            return "SD 卡独立动画",5000
        if self.stream_asset!=asset or self.overlay_key is not None or self.delta:
            from turzx_usb import clear_overlay
            self.suspend()
            clear_overlay()
            self.stream=PacedStream(asset,32)
            self.stream_asset=asset
        status = "本地动画 · USB 硬解" if isinstance(asset,Path) and asset.name.startswith("import-") else "无可用 SD 动画 · USB 硬解"
        return status,self.stream.pump()

    def leave_playing(self, asset):
        asset=smooth(asset)
        if self.active != asset:
            self.failures.pop(asset, None)
            return self.activate(asset)
        if self.overlay_key is not None or not playback_flag():
            # Clearing the foreground after playback starts can clear the video.
            play(asset if isinstance(asset, str) else video_name(asset))
            self.overlay_key = None
        return True

    def close_delta(self):
        if self.delta is not None:
            delta,self.delta=self.delta,None
            self.stream_asset=self.delta_config=self.overlay_key=None
            delta.close()

    def suspend(self):
        self.close_delta()
        if self.stream is not None:
            self.stream.close()
            self.stream = self.stream_asset = None
            request(123, status=None)
        if self.active is not None:
            self.active = None
            stop()
        self.overlay_key = None

    def retry(self):
        try:
            self.close_delta()
        except OSError:
            pass
        self.delta_failed.clear()
        self.sd_overlay_rejected=False
        self.overlay_capable=None
        if self.stream is not None:
            self.stream.close()
        self.stream = self.stream_asset = self.active = self.overlay_key = None
        self.verify_due = 0.0
        self.overlay_digest = None
        self.failures = {}
        self.stream_failures = set()
