"""H.264 transport for music and composited themes with bounded lookahead."""
import queue
import re
import struct
import subprocess
import threading
import time

from sd_theme import request, CHUNK_SIZE
from turzx_usb import _transfer, clear_overlay


FPS = 32
AUD = b"\0\0\0\1\x09"


def units(pipe):
    data = bytearray()
    while chunk := pipe.read1(65536):
        data.extend(chunk)
        while (end := data.find(AUD, 5)) >= 0:
            yield bytes(data[:end])
            del data[:end]
        if len(data)>1048576:
            raise ValueError("H.264 帧过大")
    if data:
        yield bytes(data)


def validate(packet, first):
    if not packet.startswith(AUD):
        raise ValueError("视频帧缺少边界标记")
    # Annex B inserts emulation-prevention bytes in the payload.
    types = [m[1][0]&31 for m in re.finditer(rb"\x00\x00\x01(.)",packet,re.S)]
    if not (1 in types or 5 in types) or (first and 5 not in types):
        raise ValueError("视频未从关键帧开始")
    if 5 in types and not (7 in types and 8 in types and
                           types.index(7)<types.index(8)<types.index(5)):
        raise ValueError("关键帧缺少解码参数")


def settings(backend, gop):
    if backend=="qsv":
        codec = ["-c:v","h264_qsv","-async_depth","1","-preset","veryfast",
                 "-look_ahead","0","-g",str(gop),"-bf","0","-refs","1","-b:v","3000k",
                 "-aud","1","-repeat_pps","1"]
    elif backend=="nvenc":
        codec = ["-c:v","h264_nvenc","-preset","p1","-tune","ull",
                 "-zerolatency","1","-delay","0","-g",str(gop),"-bf","0","-refs","1",
                 "-b:v","3000k","-bsf:v","h264_metadata=aud=insert,dump_extra=freq=keyframe"]
    else:
        codec = ["-c:v","libx264","-threads","1","-preset","ultrafast","-tune","zerolatency",
                 "-crf","18","-x264-params",f"aud=1:repeat-headers=1:keyint={gop}:scenecut=0:sliced-threads=0:ref=1"]
    colors = "nv12" if backend in ("nvenc","qsv") else "yuv420p"
    return codec,colors


def seekable(root, asset, cache):
    """Annex B by itself cannot seek at EOF. Remux once without re-encoding."""
    from vendor_theme import find_ffmpeg, ffmpeg_prefix
    from sd_theme import video_name
    cache.mkdir(exist_ok=True, parents=True)
    dest = cache/(video_name(asset)+".mp4")
    if dest.is_file() and dest.stat().st_size:
        from cache_policy import touch
        touch(dest)
        return dest
    temp = dest.with_suffix(".part")
    try:
        subprocess.run([*ffmpeg_prefix(find_ffmpeg(root)),"-r",str(FPS),"-f","h264",
                        "-i",str(asset),"-an","-c:v","copy","-f","mp4","-y",str(temp)],
                       check=True,timeout=6,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        temp.replace(dest)
    except subprocess.SubprocessError as error:
        raise OSError("差分背景封装失败") from error
    finally:
        temp.unlink(missing_ok=True)
    return dest


class Encoder:
    def __init__(self, root, flip, backend="x264", background=None):
        self.flip = flip
        self.error = None
        self.inputs = queue.Queue(1)
        self.outputs = queue.Queue(3)
        self.stop = threading.Event()
        self.started = time.monotonic()
        rotate = "transpose=clock" if flip else "transpose=cclock"
        codec,colors = settings(backend,128 if background else 12)
        if background:
            if backend=="x264":
                codec[codec.index("18")]="20"
            else:
                codec[codec.index("3000k")]="1700k"
        if background:
            # Loop the original wire-oriented 480 x 1920 video. Feed only the
            # latest foreground to the encoder. P pictures preserve static text.
            inputs = ["-stream_loop","-1","-i",str(background),
                      "-f","image2pipe","-framerate",str(FPS//2),"-c:v","png",
                      "-threads","1","-probesize","32","-analyzeduration","0",
                      "-i","pipe:0","-an","-filter_complex_threads","1",
                      "-filter_complex",f"[0:v]setpts=N/({FPS}*TB)[bg];"
                      f"[bg][1:v]overlay=shortest=1,format={colors}","-fps_mode","passthrough"]
        else:
            inputs = ["-f","rawvideo","-pix_fmt","rgb24","-s","1920x480",
                      "-framerate",str(FPS),"-i","pipe:0","-an","-vf","format="+colors+","+rotate]
        self.backend = backend
        from vendor_theme import find_ffmpeg, ffmpeg_prefix
        self.proc = subprocess.Popen([
            *ffmpeg_prefix(find_ffmpeg(root)), *inputs,
            *codec, "-pix_fmt",colors,"-profile:v","baseline","-maxrate","2400k" if background else "4000k","-bufsize","2000k",
            "-flush_packets","1","-f","h264","pipe:1"],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        self.threads = [threading.Thread(target=fn, daemon=True) for fn in (self.write,self.read)]
        for th in self.threads:
            th.start()

    def write(self):
        try:
            while not self.stop.is_set():
                try:
                    frame = self.inputs.get(timeout=.1)
                except queue.Empty:
                    continue
                self.proc.stdin.write(frame if isinstance(frame,bytes) else frame.tobytes())
                self.proc.stdin.flush()
                del frame
        except (OSError,ValueError) as e:
            self.error = e

    def read(self):
        try:
            for i,packet in enumerate(units(self.proc.stdout)):
                validate(packet,i==0)
                self.outputs.put(packet,timeout=.65)
        except (OSError,ValueError,queue.Full) as e:
            self.error = e

    def close(self):
        self.stop.set()
        if self.proc.poll() is None:
            self.proc.kill()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired as exc:
            raise OSError("编码器退出超时") from exc
        for th in self.threads:
            th.join(.65)
        for file in (self.proc.stdin,self.proc.stdout):
            try:
                file.close()
            except OSError:
                pass


def begin():
    request(123,status=None)
    clear_overlay()
    request(52,status=None)
    request(15,arguments=bytes([FPS]),status=None)
    limit=struct.unpack_from(">I",request(17,status=None,minimum=12),8)[0]
    return min(limit or CHUNK_SIZE, CHUNK_SIZE)


def send(packet, limit):
    for i in range(0,len(packet),limit):
        part = packet[i:i+limit]
        reply = _transfer(121, part, arguments=struct.pack(">IB",len(part),0),raw_reply=True)
        if len(reply)>=2 and reply[0]==121 and reply[1]!=200:
            raise OSError("小屏拒绝音乐视频帧")


class Video:
    """Keep FFmpeg and the device stream open across short GUI work batches."""
    def __init__(self, root, flip, backend="x264", background=None):
        self.encoder = Encoder(root, flip, backend, background) if background else Encoder(root,flip,backend)
        try:
            self.limit = begin()
        except Exception:
            self.encoder.close()
            raise
        self.stopped = threading.Event()
        self.error = None
        self.fps = 0.
        self.slow_windows = 0
        # One in transit, one awaiting the next delimiter and one in production.
        # The two-input filter also needs a future foreground timestamp.
        self.stride = 2 if background else 1
        self.slots = threading.BoundedSemaphore(4 if background else 3)
        self.sender = threading.Thread(target=self.transmit, daemon=True)
        self.sender.start()

    def timeout(self):
        # The first hardware session may need time for driver initialization.
        if not self.fps and (self.stride>1 or self.encoder.backend in ("qsv","nvenc")):
            return max(.8, 9-(time.monotonic()-self.encoder.started))
        return .8

    def reserve(self):
        enc = self.encoder
        if self.error is not None:
            raise self.error
        if enc.error is not None or enc.proc.poll() is not None:
            raise OSError("实时编码器已停止")
        until=time.monotonic()+self.timeout()
        while not self.slots.acquire(timeout=.08):
            if self.error is not None:
                raise self.error
            if self.stopped.is_set() or enc.error is not None or enc.proc.poll() is not None:
                raise OSError("编码器已停止")
            if time.monotonic()>=until:
                raise OSError("小屏视频发送超时")

    def push(self, image, *, reserved=False):
        if not reserved:
            self.reserve()
        try:
            until=time.monotonic()+self.timeout()
            while True:
                try:
                    self.encoder.inputs.put(image, timeout=.08)
                    break
                except queue.Full:
                    if self.stopped.is_set() or time.monotonic()>=until:
                        raise
        except queue.Full as exc:
            self.slots.release()
            raise OSError("实时编码器超时") from exc

    def transmit(self):
        try:
            self.run()
        except (OSError,ValueError) as exc:
            self.error = exc

    def run(self):
        ready = self.encoder.outputs
        sent = total = 0
        deadline = window = None
        while not self.stopped.is_set():
            try:
                packet = ready.get(timeout=.08)
            except queue.Empty:
                continue
            # If the host stalls, check the decoder before catching up.
            late = deadline is not None and time.perf_counter()-deadline > 1/FPS
            if sent % 16 == 0 or late:
                wait_until = time.monotonic()+1.5
                while request(122,status=None,minimum=9)[8] > 3:
                    if time.monotonic()>wait_until:
                        raise OSError("视频队列阻塞")
                    if self.stopped.wait(.012):
                        return
            # Anchor the first interval after the device has room for frames.
            if deadline is None:
                deadline = window = time.perf_counter()
            pause = deadline-time.perf_counter()
            if pause>0:
                time.sleep(pause)
            if self.stopped.is_set():
                return
            send(packet,self.limit)
            total += 1
            if total % self.stride == 0:
                self.slots.release()
            now = time.perf_counter()
            # Recover small scheduler slips without flooding the decoder.
            deadline = max(now+.45/FPS,deadline+1/FPS)
            sent += 1
            if now-window >= 2:
                self.fps = sent/(now-window)
                self.slow_windows = self.slow_windows+1 if self.fps<30 else 0
                sent, window = 0, now

    def close(self):
        self.stopped.set()
        self.sender.join()
        try:
            self.encoder.close()
        finally:
            request(123,status=None)



class DeltaStream:
    """Bounded producer, last-change-wins. Only the decoder sees every frame."""
    def __init__(self,root,asset,backend,first):
        bg = seekable(root,asset,root/".theme-cache")
        self.video = Video(root,False,backend,bg)
        self.latest = first
        self.error = None
        self.worker = threading.Thread(target=self.feed,name="Delta",daemon=True)
        self.worker.start()

    def feed(self):
        video = self.video
        try:
            while not video.stopped.is_set():
                video.reserve()
                if video.stopped.is_set():
                    return
                video.push(self.latest,reserved=True)
        except (OSError,ValueError) as err:
            self.error=err

    def pump(self):
        if self.error:
            raise self.error
        if self.video.error:
            raise self.video.error
        if self.video.slow_windows>=2:
            raise OSError("帧率不足，已切回分层播放")
        return 500

    def close(self):
        # Stop accepting inputs first. A blocked producer owns its own old
        # video, never the next USB session.
        self.video.stopped.set()
        try:
            self.video.close()
        finally:
            self.worker.join(.25)
            self.latest=None
