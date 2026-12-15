"""Encode a single revolution from one still, then replay on the panel decoder."""
import io
import time
import subprocess
import threading
from PIL import Image, ImageDraw
from vendor_theme import find_ffmpeg, ffmpeg_prefix
from music_panel import track_header, artwork
from live_video import AUD,FPS,units,settings,validate

SECONDS=12
COUNT=FPS*SECONDS


class Cursor(io.BytesIO):
    """Independent cursor, including when restarting the same cover after pause."""
    def __init__(self,clip):
        super().__init__(clip.frames[0])
        self.clip=clip
        self.index=0

    def seek(self, offset, whence=0):
        if offset or whence:
            raise ValueError("唱片只支持循环播放")
        self.index=0
        return super().seek(0)

    def read1(self, size):
        clip=self.clip
        with clip.ready:
            ok=clip.ready.wait_for(lambda:self.index<len(clip.frames) or clip.done, timeout=.75)
            if not ok or clip.error:
                raise OSError("唱片缓存中断")
            if self.index==len(clip.frames):
                return b""
            frame=clip.frames[self.index]
            self.index+=1
            return frame


class Clip:
    parent=None

    def __init__(self):
        self.frames=[]
        self.st_size=0
        self.ready=threading.Condition()
        self.done=False
        self.error=None

    def append(self,frame):
        if not frame.startswith(AUD) or len(self.frames)>=COUNT or self.st_size+len(frame)>10*1024**2:
            raise ValueError("唱片视频格式或大小异常")
        with self.ready:
            self.frames.append(frame)
            self.st_size+=len(frame)
            self.ready.notify_all()

    def finish(self,error=None):
        with self.ready:
            self.error=error or ("唱片循环帧数不符" if len(self.frames)!=COUNT else None)
            self.done=True
            self.ready.notify_all()

    def open(self,mode):
        return Cursor(self)

    def stat(self):
        return self


def sheet(key):
    title,singer,album,data,flip=key
    base=track_header("playing",title,singer,album,data)
    cover,mask,_,_=artwork(data)
    atlas=Image.new("RGBA",(2144,480))
    atlas.paste(base,(0,0))
    sticker=cover.convert("RGBA")
    sticker.putalpha(mask)
    ImageDraw.Draw(sticker).ellipse((105,105,119,119),fill="#0a1016",outline="#a2b2bc",width=2)
    atlas.paste(sticker,(1920,0))
    return atlas.tobytes()


def command(root,flip,backend="x264"):
    codec,colors=settings(backend,32)
    direction="clock" if flip else "cclock"
    # The static deck and the 224px label share one raw input. Only the label
    # is rotated. Frames 0..383 sample one turn, without a duplicate endpoint.
    graph=(f"split=2[base][disc];[base]crop=1920:480:0:0,format=yuv420p,"
           f"loop=loop={COUNT-1}:size=1:start=0,setpts=N/({FPS}*TB)[deck];"
           f"[disc]crop=224:224:1920:0,loop=loop={COUNT-1}:size=1:start=0,"
           f"setpts=N/({FPS}*TB),rotate=2*PI*n/{COUNT}:fillcolor=none[sticker];"
           f"[deck][sticker]overlay=138:128:shortest=1,transpose={direction}")
    return [*ffmpeg_prefix(find_ffmpeg(root)), "-f","rawvideo","-pix_fmt","rgba",
            "-s","2144x480","-framerate",str(FPS),"-i","pipe:0","-an","-vf",graph,
            "-frames:v",str(COUNT),*codec,"-profile:v","baseline","-pix_fmt",colors,
            "-maxrate","4000k","-bufsize","2000k",
            "-f","h264","pipe:1"]


class Turn:
    def __init__(self, root, key, backend="x264"):
        self.backend=backend
        self.key=key
        self.clip=Clip()
        self.proc=None
        self.cancel=threading.Event()
        self.started=time.monotonic()
        self.worker=threading.Thread(target=self.prepare,args=(root,),daemon=True,name="Vinyl")
        self.worker.start()

    def prepare(self, root):
        error=None
        try:
            pixels=sheet(self.key)
            if self.cancel.is_set():
                return
            with subprocess.Popen(command(root,self.key[-1],self.backend), stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS) as proc:
                self.proc=proc
                try:
                    if self.cancel.is_set():
                        return
                    proc.stdin.write(pixels)
                    proc.stdin.close()
                    del pixels
                    for packet in units(proc.stdout):
                        validate(packet,not self.clip.frames)
                        self.clip.append(packet)
                    if proc.wait(timeout=2):
                        error="唱片编码失败"
                finally:
                    if proc.poll() is None:
                        proc.kill()
        except (ValueError,OSError,subprocess.SubprocessError) as exc:
            error=str(exc)
        finally:
            self.proc=None
            self.clip.finish(error)

    def close(self):
        self.cancel.set()
        proc=self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        self.worker.join(1)
