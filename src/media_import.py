"""Local, bounded FFmpeg import. The resulting clips play without the source."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time

import live_video

STILL = {".jpg",".jpeg",".png",".webp"}
FORMATS = STILL | {".mp4",".mov",".mkv",".gif",".m4v",".avi",".webm"}
LIMIT = 24_000_000
PREFIX = "导入 · "


@dataclass(frozen=True)
class Movie:
    folder: Path
    label: str
    frames: int
    still: bool

    def asset(self,flip):
        direction = "flip" if flip else "normal"
        return self.folder / f"import-{self.folder.name}-{direction}.h264"

    @property
    def poster(self):
        return self.folder / "poster.jpg"


def load(folder):
    if not re.fullmatch("[0-9a-f]{20}",folder.name):
        return None
    try:
        info = folder/"info.json"
        if info.stat().st_size>4096:
            return None
        data = json.loads(info.read_text("utf8"))
        title,frames = data["title"],data["frames"]
        if not isinstance(title,str) or not title or not title.isprintable() or type(frames)!=int or frames<1:
            return None
        clip = Movie(folder,f"{PREFIX}{title[:70]}  ·  {folder.name[:8]}",frames,data["still"] is True)
        for flip,k in ((False,"normal"),(True,"flip")):
            if not 0 < clip.asset(flip).stat().st_size == data[k] < LIMIT:
                return None
        return clip
    except (ValueError,TypeError,OSError,KeyError,RecursionError):
        return None


def catalog(root):
    found = {}
    for folder in (root/"animations").glob("*"):
        clip = load(folder)
        if clip:
            found[clip.label] = clip
    return found


def check(cancel):
    if cancel.is_set():
        raise ValueError("导入已取消。")


def encode(exe,source,dest,movie,cancel,status):
    # One decoder, two hardware orientations, and a small logical preview.
    common = [str(exe),"-hide_banner","-nostdin","-y","-threads","2",
              "-filter_complex_threads","1","-protocol_whitelist","file"]
    if movie.still:
        common += ["-f","image2","-pattern_type","none"]
    elif source.suffix.lower()==".gif":
        common += ["-f","gif","-ignore_loop","1"]
    else:
        common += ["-format_whitelist","mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi"]
    common += ["-i",str(source)]
    flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    probe = subprocess.run(common,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE,timeout=12,creationflags=flags)
    text = probe.stderr.decode("utf8","replace")
    if "Video:" not in text:
        raise ValueError("无法读取画面，请检查本地文件格式或编码。")
    duration = re.search(r"Duration:\s+(\d+):(\d+):(\d+(?:\.\d+)?)",text)
    seconds = 0
    if duration:
        h,m,s = map(float,duration.groups())
        seconds = 3600*h+60*m+s
    if movie.still:
        seconds = 2
    rate = max(250,min(5000,int(168000/max(seconds,1))))
    filters = ("[0:V:0]setpts=PTS-STARTPTS,"
               "crop=w='min(iw,ih*4/if(gt(sar,0),sar,1))':h='min(ih,iw*if(gt(sar,0),sar,1)/4)',"
               "scale=1920:480:flags=lanczos,setsar=1,format=yuv420p,")
    if movie.still:
        filters += "tpad=stop_mode=clone:stop_duration=2,"
    filters += ("fps=32,split=3[n][f][p];[n]transpose=cclock[normal];"
                "[f]transpose=clock[flip];[p]scale=876:219[poster]")
    args = common[:1]+["-loglevel","error","-xerror","-nostats","-progress",str(dest/"progress")]+common[1:]
    args.extend(["-filter_complex",filters])
    for flip,tag in ((False,"normal"),(True,"flip")):
        args.extend(["-map",f"[{tag}]","-an","-threads","2","-c:v","libx264","-preset","veryfast",
                     "-profile:v","baseline","-pix_fmt","yuv420p","-g","64","-crf","20",
                     "-maxrate",f"{rate}k","-bufsize",f"{rate}k","-x264-params","aud=1:repeat-headers=1",
                     "-fs",str(LIMIT),"-f","h264"])
        if movie.still:
            args.extend(["-frames:v","64"])
        args.append(str(dest/movie.asset(flip).name))
    args.extend(["-map","[poster]","-frames:v","1","-threads","1","-q:v","3",str(dest/"poster.jpg")])
    start = time.monotonic()
    check(cancel)
    with (dest/"errors").open("wb") as log, subprocess.Popen(
            args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=log,creationflags=flags) as proc:
        try:
            while proc.poll() is None:
                check(cancel)
                if time.monotonic()-start > max(180,min(1800,seconds*5)):
                    raise ValueError("转换超时，请改用较短的视频。")
                try:
                    with (dest/"progress").open("rb") as info:
                        info.seek(max(0,info.seek(0,2)-1024))
                        progress = re.findall(rb"out_time_us=(\d+)",info.read())
                    if progress:
                        t=int(progress[-1])/1e6
                        status(f"正在转码  {min(99,int(100*t/seconds))}%" if seconds else f"已转换 {t:.1f} 秒")
                except OSError:
                    pass
                cancel.wait(.18)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if proc.returncode:
            raise ValueError("转换失败，请检查文件有无损坏或尝试其他编码。")


def convert(root,source,cancel,status):
    source=source.absolute()
    if source.suffix.lower() not in FORMATS or not source.is_file():
        raise ValueError("请选择支持的本地视频或图片。")
    base=root/"animations"
    base.mkdir(exist_ok=True)
    stamp=source.stat()
    digest=sha256(b"turzx-import-v1")
    status("正在核对文件…")
    with source.open("rb") as file:
        while chunk:=file.read(512*1024):
            check(cancel)
            digest.update(chunk)
    folder=base/digest.hexdigest()[:20]
    existing=load(folder)
    if existing:
        return existing
    if folder.exists():
        raise ValueError("同名缓存不完整，请检查动画目录。")
    title="".join(c for c in source.stem if c.isprintable()).strip()[:70] or "动画"
    movie=Movie(folder,"",0,source.suffix.lower() in STILL)
    data={"title":title,"still":movie.still}
    status("正在生成正向和 180° 版本…")
    with TemporaryDirectory(prefix=".encoding-",dir=base) as work:
        dest=Path(work)
        try:
            encode(root/"tools"/"ffmpeg.exe",source,dest,movie,cancel,status)
        except subprocess.TimeoutExpired:
            raise ValueError("读取媒体超时，请检查文件。") from None
        check(cancel)
        for flip,tag in ((False,"normal"),(True,"flip")):
            path=dest/movie.asset(flip).name
            data[tag]=path.stat().st_size
            if data[tag]>=LIMIT:
                raise ValueError("转换后超出小屏单文件 24 MB 限制，请缩短素材。")
            count=0
            with path.open("rb") as file:
                for packet in live_video.units(file):
                    check(cancel)
                    live_video.validate(packet,count==0)
                    count+=1
            if not count or data.get("frames",count)!=count:
                raise ValueError("未取得两份完整的动画。")
            data["frames"]=count
        after=source.stat()
        if (stamp.st_size,stamp.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
            raise ValueError("转换中原文件已变化，请重新导入。")
        if not (dest/"poster.jpg").is_file():
            raise ValueError("无法生成预览。")
        for file in ("errors","progress"):
            (dest/file).unlink(missing_ok=True)
        (dest/"info.json").write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
        check(cancel)
        dest.rename(folder)
    result=load(folder)
    if not result:
        raise ValueError("导入后未能核实文件，请重新选择。")
    return result
