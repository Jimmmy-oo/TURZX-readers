"""On-demand SD inventory and one-shot removal for the 0088 panel."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import time

import sd_theme as sd
import turzx_usb as usb

FIRMWARE = "turzx_0001_0029"
GENERATED = re.compile(
    r"reader-((?:full|read-left|read-right|ocean)-(?:flip|normal)|theme-[0-9a-f]{20}|import-[0-9a-f]{20}-(?:flip|normal)|vinyl)-[0-9a-f]{14}\.h264"
)
# Non-reader files may only be removed by a direct, unambiguous directory entry.
PLAIN = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9 _.-]{0,139}\.[hH]264")


def describe(name):
    match = GENERATED.fullmatch(name)
    if not match:
        return "卡内视频"
    stem = match[1]
    if stem == "vinyl":
        return "导出唱片"
    if stem.startswith("import-"):
        return "导入 · "+("180°" if stem.endswith("-flip") else "正向")
    if stem.startswith("theme-"):
        return "阅读器主题"
    mode, direction = stem.rsplit("-",1)
    title = {"full":"魅蓝", "read-left":"左侧阅读", "read-right":"右侧阅读", "ocean":"海洋馆"}[mode]
    return title + (" · 180°" if direction == "flip" else " · 正向")


def safe_name(name):
    return bool(PLAIN.fullmatch(name) and ".." not in name and " ." not in name)


def units(size):
    for threshold, label in ((1024**3,"GiB"),(1024**2,"MiB"),(1024,"KiB")):
        if size >= threshold:
            return f"{size/threshold:.2f} {label}"
    return f"{size} B"


@dataclass(frozen=True)
class Video:
    name: str
    size: int
    listed: bool
    complete: bool
    title: str = ""

    @property
    def removable(self):
        return self.complete and self.size > 0 and safe_name(self.name) and (self.listed or bool(GENERATED.fullmatch(self.name)))


@dataclass(frozen=True)
class Inventory:
    storage: tuple
    files: tuple
    firmware: str
    active: str


def active_name(player):
    if isinstance(player.active, Path):
        return sd.video_name(player.active)
    return player.active or ""


def capacity():
    total,used,free = sd.storage()
    if not total:
        raise OSError("未检测到 SD 卡，请插卡后刷新。")
    if max(used, free)>total or min(used,free)<0:
        raise OSError("小屏返回的容量异常，请重新读取。")
    return total,used,free


class Catalog:
    """The index holds hints, never evidence that a file exists on this card."""
    def __init__(self, root):
        self.root = root
        self.index = root / ".theme-cache" / "sd-videos.json"
        self.invalidate()

    def invalidate(self):
        self.snapshot = None
        self.expires = 0

    def browse(self, player, extras, epoch):
        # A brief preview cache only. Playback and deletion verify the device.
        snap = self.snapshot
        if (snap is not None and self.epoch==epoch and time.monotonic()<self.expires
                and snap.active==active_name(player) and all(name in self.names for name in extras)):
            deadline=self.expires
            self.invalidate()
            if (snap.firmware,snap.storage)==(usb.panel_version(),capacity()):
                self.snapshot = snap
                self.expires = deadline
                return snap
        return self.scan(player,extras,epoch=epoch)

    def hints(self):
        try:
            if self.index.stat().st_size > 256*1024:
                return {}
            data = json.loads(self.index.read_text("utf8"))
            if isinstance(data,dict):
                return {n:s for n,s in list(data.items())[-512:] if GENERATED.fullmatch(n)
                        and type(s) is int and 0 < s < 24_000_000}
        except (ValueError,OSError,RecursionError):
            pass
        return {}

    def remember(self, known):
        before = self.hints()
        merged = dict(before)
        for n,s in known.items():
            if GENERATED.fullmatch(n) and 0 < s < 24_000_000:
                merged[n] = s
        if before == merged:
            return
        try:
            self.index.parent.mkdir(exist_ok=True)
            tmp = self.index.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(list(merged.items())[-512:])),encoding="utf8")
            tmp.replace(self.index)
        except OSError:
            pass  # A read-only application directory must not disable playback.

    def titles(self):
        path = self.index.with_name("sd-titles.json")
        try:
            if path.stat().st_size<=256*1024:
                titles = json.loads(path.read_text("utf8"))
                if isinstance(titles,dict):
                    return {k:v for k,v in titles.items() if re.fullmatch("theme-[0-9a-f]{20}|import-[0-9a-f]{20}-(?:normal|flip)",k)
                            and isinstance(v,str) and len(v)<180 and v.isprintable()}
        except (ValueError,OSError,RecursionError):
            pass
        return {}

    def installed(self,name,size,title=None):
        self.invalidate()
        self.remember({name:size})
        match = GENERATED.fullmatch(name)
        if title and match and match[1].startswith(("theme-","import-")):
            titles = self.titles()
            if titles.get(match[1])!=title:
                titles[match[1]]=title
                try:
                    dest = self.index.with_name("sd-titles.json")
                    tmp = dest.with_suffix(".tmp")
                    tmp.write_text(json.dumps(titles,ensure_ascii=False),encoding="utf8")
                    tmp.replace(dest)
                except OSError:
                    pass

    def candidates(self):
        known = self.hints()
        for folder in (sd.ASSET_DIR, sd.ASSET_DIR/"smooth", self.root/"standby", self.index.parent):
            for asset in folder.glob("*.h264"):
                if not re.fullmatch(r"(?:(?:full|read-left|read-right|ocean)-(?:flip|normal)|theme-[0-9a-f]{20})\.h264",asset.name):
                    continue
                try:
                    size = asset.stat().st_size
                    if 0 < size < 24_000_000 and asset.is_file():
                        known[sd.video_name(asset)] = size
                except OSError:
                    continue
        return known

    def scan(self,player,extras=(),*,epoch=None):
        self.invalidate()
        firmware = usb.panel_version()
        capacity()
        listed = set(sd.list_videos())
        known = self.candidates()
        active = active_name(player)
        names = set(listed) | set(known)
        for name in (*extras,active):
            if GENERATED.fullmatch(name):
                names.add(name)
        titles = self.titles()
        found = []
        for name in sorted(names,key=str.casefold):
            size = sd.remote_size(sd.video_path(name))
            if size > 0:
                match = GENERATED.fullmatch(name)
                title = titles.get(match[1],"") if match else ""
                found.append(Video(name,size,name in listed,known.get(name,size)==size,title))
        found.sort(key=lambda v: (bool(v.title),v.title.casefold()))
        space = capacity()
        self.remember({v.name:v.size for v in found if v.complete})
        self.epoch = epoch
        self.names = {v.name for v in found}
        self.expires = time.monotonic()+30
        self.snapshot = Inventory(space,tuple(found),firmware,active)
        return self.snapshot

    def remove(self,inventory,item,player,cancelled):
        self.invalidate()
        if (inventory.firmware != FIRMWARE or item not in inventory.files or not item.removable
                or len(usb.interface_paths()) != 1 or usb.panel_version() != FIRMWARE):
            raise ValueError("设备或文件未通过核验，未删除。")
        path = sd.video_path(item.name)
        if item.name in (inventory.active,active_name(player)):
            raise ValueError("请先切换到其他视频。")
        if (cancelled() or capacity()!=inventory.storage
                or (not GENERATED.fullmatch(item.name) and item.name not in sd.list_videos())):
            raise ValueError("SD 卡内容有变化，请刷新后重试。")
        if sd.remote_size(path)!=item.size:
            raise ValueError("文件长度已变化或文件已移除。")
        # The main executor excludes uploads. Join the independent stream worker
        # before the final playback/size checks and the single destructive command.
        player.suspend()
        if sd.playback_flag()!=0 or sd.remote_size(path)!=item.size or cancelled():
            raise ValueError("设备正在播放或状态已变化，已取消删除。")
        try:
            ack = sd.request(42,arguments=sd.path_arguments(path))
            if ack[:2]!=b"\x2a\xc8":
                raise OSError("删除应答异常")
        except OSError:
            # The packet may have reached the device. Never repeat command 42.
            if usb.panel_version()!=FIRMWARE or capacity()[0]!=inventory.storage[0]:
                raise OSError("删除结果不确定，请重新读取 SD 卡。")
        time.sleep(.20)
        if cancelled() or sd.remote_size(path)!=0 or capacity()[0]!=inventory.storage[0]:
            raise OSError("未确认文件已删除，请刷新核对。")
