"""Local Windows music sessions. Native WinRT objects live only on the caller thread."""
import base64
from functools import lru_cache
import ctypes as C
import json
import math
import os
from pathlib import Path
import re
import sys
import time

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
SOURCES = (("网易云音乐", ("cloudmusic", "netease")), ("酷我音乐", ("kwmusic", "kuwo")),
           ("洛雪音乐", ("lx-music",)), ("QQ 音乐", ("qqmusic",)), ("酷狗音乐", ("kugou",)),
           ("Spotify", ("spotify",)), ("Apple Music", ("applemusic",)),
           ("foobar2000", ("foobar2000",)), ("MusicBee", ("musicbee",)), ("AIMP", ("aimp",)))


def player_name(app):
    name = app.casefold()
    return next((label for label, tags in SOURCES if any(t in name for t in tags)), "Windows 音乐")


class Info(C.Structure):
    _fields_ = ([(k, C.c_wchar * 384) for k in ("app", "title", "artist", "album")]
                + [(k, C.c_double) for k in ("position", "duration", "rate", "age")]
                + [("playing", C.c_int)])


def legacy_title(title):
    parts = [s.strip() for s in re.split(r"\s+[-–—]\s+", title.strip())]
    labels = ("酷我音乐","酷我音乐盒","网易云音乐","qq音乐","酷狗音乐","kuwo music")
    parts = [s for s in parts if s and s.casefold() not in labels]
    return (parts[0], " - ".join(parts[1:])) if parts else ("","")


@lru_cache(maxsize=1)
def _media_api(path):
    return C.CDLL(path)


class Session:
    def __init__(self, library=None):
        dll = _media_api(str(library or ROOT / "_internal" / "turzx_media.dll"))
        void = C.c_void_p
        for name, result, args in (("media_open", void, ()), ("media_close", None, (void,)),
                                   ("media_read", C.c_int, (void, C.POINTER(Info))),
                                   ("legacy_read", C.c_int, (C.POINTER(Info),)),
                                   ("media_cover", C.c_uint, (void, void, C.c_uint))):
            fn = getattr(dll, name)
            fn.restype, fn.argtypes = result, args
        self.dll, self.handle = dll, dll.media_open()
        if not self.handle:
            raise OSError("本机媒体会话不可用")

    def close(self):
        if self.handle:
            self.dll.media_close(self.handle)
            self.handle = None

    def read(self):
        info = Info()
        result = self.dll.media_read(self.handle, C.byref(info))
        if result < 0:
            raise OSError("媒体会话已更改")
        if not result or not info.playing:
            other = Info()
            if self.dll.legacy_read(C.byref(other)) and (not result or
                    player_name(other.app) != player_name(info.app)):
                other.title, other.artist = legacy_title(other.title)
                if other.title:
                    other.legacy = True
                    return other
        return info if result else None

    def cover(self):
        buf = C.create_string_buffer(2_000_000)
        n = self.dll.media_cover(self.handle, buf, len(buf))
        if not n:
            return ""
        return "data:image/jpeg;base64," + base64.b64encode(buf[:n]).decode("ascii")


def local_lrc(title, artist, folder=""):
    def clean(value):
        return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", value).strip(" .")[:114]
    title, artist = clean(title), clean(artist)
    if not title:
        return ""
    music = Path.home() / "Music"
    roots = [ROOT / "lyrics", music / "Lyrics", music]
    if folder:
        roots.insert(0, Path(folder))
    for root in roots:
        for name in (f"{artist} - {title}", f"{title} - {artist}", title):
            path = root / (name + ".lrc")
            try:
                if path.is_reserved() or not path.is_file() or path.stat().st_size > 524288:
                    continue
                with path.open("rb") as f:
                    data = f.read(524289)
                if len(data) > 524288:
                    continue
                for encoding in ("utf-8-sig", "utf-16", "gb18030"):
                    try:
                        value = data.decode(encoding)
                        if re.search(r"\[\d+:\d+", value):
                            return value
                    except UnicodeError:
                        pass
            except OSError:
                pass
    return ""


def _matches(data, title, artist):
    def norm(s):
        return re.sub(r"[\s、,/＆&;，]+", "", s.casefold())
    singers = [a["name"] for a in data["artists"]]
    return (norm(data["name"]) == norm(title) and singers and
            norm(artist) in (norm("".join(singers)), norm(singers[0])))


def cloud_song(title, artist, database=None):
    """Match only live metadata. Older clients can skip history writes on auto-next."""
    import sqlite3
    if database is None:
        database = Path(os.environ.get("LOCALAPPDATA","")) / "NetEase/CloudMusic/Library/webdb.dat"
    if not artist.strip() or not title.strip():
        return None
    last_end = 0.
    try:
        if database.is_file():
            db = sqlite3.connect(database.as_uri()+"?mode=ro&immutable=1", uri=True, timeout=.1)
            try:
                row = db.execute("SELECT playtime,id,substr(jsonStr,1,131072) FROM historyTracks "
                                 "ORDER BY playtime DESC LIMIT 1").fetchone()
            finally:
                db.close()
            if row:
                stamp, number, meta = row
                data = json.loads(meta)
                duration, started = float(data["duration"])/1000, float(stamp)/1000
                if 0 < duration < 86400 and math.isfinite(started):
                    if (re.fullmatch(r"[1-9][0-9]{0,15}", str(number)) and
                            _matches(data,title,artist) and -5 <= time.time()-started <= duration+5):
                        return str(number), duration, started
                    last_end = started + duration
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError):
        pass
    # Read only the local queue. Never send the list, search terms or ambiguous matches.
    try:
        path = database.parent.parent / "webdata" / "file" / "playingList"
        if path.stat().st_size > 6_000_000:
            return None
        matches = {}
        for item in json.loads(path.read_bytes())["list"]:
            data = item.get("track") or {}
            if not data.get("artists") or not data.get("name") or not _matches(data,title,artist):
                continue
            number = str(data.get("id") or item.get("id"))
            duration = float(data["duration"])/1000
            if re.fullmatch(r"[1-9][0-9]{0,15}",number) and 0 < duration < 86400:
                matches[number] = duration
        if len(matches)==1:
            number,duration = next(iter(matches.items()))
            # Only extrapolate the previous natural transition when corroborated by a DB update.
            started = 0.
            if (0 < time.time()-last_end < duration and
                    abs(database.stat().st_mtime-last_end) < 5):
                started = last_end
            return number, duration, started
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError, RecursionError):
        pass
    return None


_ROW = re.compile(r"^\[(\d{1,8}),\d{1,8}\](.*)")
_TOKEN = re.compile(r"\((\d{1,8}),(\d{1,8}),-?\d{1,4}\)")


def word_lrc(yrc):
    """Convert absolute NetEase millisecond word stamps to row-relative LX stamps."""
    result = []
    for raw in yrc.splitlines():
        row = _ROW.match(raw)
        if not row:
            continue
        start, body = int(row[1]), row[2]
        if start >= 60_000_000 or not _TOKEN.search(body):
            continue
        def word(m):
            return f"<{max(0,int(m[1])-start)},{m[2]}>"
        result.append(f"[{start//60000:02}:{start//1000%60:02}.{start%1000:03}]" +
                      _TOKEN.sub(word, body))
    return "\n".join(result)


def lyric_fields(doc):
    def field(name):
        entry = doc.get(name)
        value = entry.get("lyric") if isinstance(entry,dict) else None
        return value if isinstance(value,str) else ""
    words = word_lrc(field("yrc"))
    translated = (field("ytlrc") if words else "") or field("tlyric")
    text = words or field("lrc")
    if re.search(r"(?m)^\s*\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\].*\S",text):
        return text, translated
    return "", ""


def cloud_lyrics(number):
    # No search, account, cookies, proxy or redirects. Send only the validated song ID.
    if not re.fullmatch(r"[1-9][0-9]{0,15}", number):
        return "", ""
    from http.client import HTTPSConnection, HTTPException
    for path in ("/api/song/lyric/v1?id="+number+"&lv=-1&tv=-1&yv=-1&kv=-1",
                 "/api/song/lyric?os=pc&id="+number+"&lv=-1&kv=-1&tv=-1"):
        conn = HTTPSConnection("music.163.com", timeout=4)
        try:
            conn.request("GET", path,
                         headers={"Referer":"https://music.163.com/", "User-Agent":"Mozilla/5.0"})
            with conn.getresponse() as res:
                if res.status in (403,429):
                    break
                if res.status != 200:
                    continue
                body = res.read(1048577)
                if len(body) > 1048576:
                    continue
                text, translated = lyric_fields(json.loads(body))
                if text:
                    return text, translated
        except (ValueError, AttributeError, OSError, HTTPException, RecursionError):
            pass
        finally:
            conn.close()
    return "", ""


def timeline(info):
    if (0 < info.duration < 86400 and 0 <= info.position <= info.duration
            and 0 <= info.age <= 86400):
        rate = info.rate if 0 < info.rate <= 8 else 1.
        return min(info.duration, info.position + (info.age*rate if info.playing else 0.))
    return None


class External:
    """Single writer. Publish tracks only after initialization. Never wait for HTTP on USB."""
    def __init__(self):
        self.track = self.key = self.song = self.request = None
        self.retry = 0.
        self.art = False
        self.options = None
        self.cloud_cache = {}
        self.next_try = 0.

    def fetch(self, number):
        from concurrent.futures import Future
        task = Future()
        def download():
            try:
                task.set_result(cloud_lyrics(number))
            except Exception:
                task.set_result(("", ""))
        import threading
        threading.Thread(target=download, daemon=True, name="SongLyrics").start()
        return number, task

    def update(self, info, owner, cover):
        from lx_lyrics import Track
        if not info:
            self.track = self.key = self.song = None
            return None
        now = time.monotonic()
        source = player_name(info.app)
        key = info.app, info.title, info.artist
        options = owner.folder, owner.cloud_enabled
        changed = key != self.key
        pos = timeline(info)
        if changed:
            self.key, self.song, self.retry, self.art = key, None, 0., False
            self.next_try = 0.
            self.first_seen = now
            t = self.track = Track()
            t.name, t.singer, t.album = info.title, info.artist, info.album
            t.source = source
            t.estimated = pos is None
        t = self.track
        if changed or self.options != options:
            self.options = options
            t.lines = t.plain = []
            t.translation = []
            local = local_lrc(t.name, t.singer, owner.folder)
            if local:
                t.update("lyric", local)
        status = "playing" if info.playing else "paused"
        if t.status != status:
            t.update("status", status)
        if pos is not None:
            t.estimated = False
            t.duration = info.duration
            t.rate = info.rate if 0 < info.rate <= 8 else 1.
            if changed or abs(t.position(now)-pos) > .12:
                t.update("progress", pos)
        if source == "网易云音乐" and now >= self.retry and (
                not self.song or (not self.song[2] and now - self.first_seen < 12) or (t.estimated and info.playing and t.duration and
                                   t.position(now) >= t.duration-.2)):
            self.retry = now + (1.5 if changed else 4.)
            song = cloud_song(t.name, t.singer)
            if song and song != self.song:
                self.song = song
                number, duration, started = song
                if t.estimated:
                    t.duration = duration
                    elapsed = time.time()-started
                    if not changed and t.manual and t.position(now) >= duration-.2:
                        t.manual = False
                    if info.playing and started and 0 <= elapsed <= duration and not t.manual:
                        t.update("progress", elapsed)
        if owner.with_art and not self.art and not getattr(info, "legacy", False):
            t.cover = cover()
            self.art = True
        if not t.lines and self.song and owner.cloud_enabled:
            number = self.song[0]
            # A single in-flight lookup; a late response cannot replace the next song.
            if self.request and self.request[1].done():
                requested, future = self.request
                if len(self.cloud_cache) >= 4:
                    self.cloud_cache.pop(next(iter(self.cloud_cache)))
                result = future.result()
                if result[0]:
                    self.cloud_cache[requested] = result
                elif requested == number:
                    self.next_try = now + 45
                self.request = None
            if number in self.cloud_cache:
                original, translated = self.cloud_cache[number]
                if original:
                    t.update("lyric", original)
                    t.update("tlyric", translated)
                    if not t.lines:
                        self.cloud_cache[number] = ("","")
            elif not self.request and now >= self.next_try:
                self.request = self.fetch(number)
        return t


def watch(owner):
    client = None
    feed = External()
    errors = 0
    try:
        # LX publishes its own higher precision clock and word timings.
        owner.stop.wait(.35)
        while owner.enabled and not owner.stop.is_set():
            local = owner.track
            if local and local.status == "playing":
                owner.external = None
                if client:
                    client.close()
                    client = None
                feed.update(None, owner, None)
                owner.stop.wait(1.)
                continue
            try:
                if client is None:
                    client = Session()
                info = client.read()
                track = feed.update(info, owner, client.cover)
                if not owner.enabled:
                    break
                owner.external = track
                errors = 0
                delay = .9 if info and info.playing else 1.8
            except (OSError, AttributeError, TypeError, ValueError, OverflowError, RecursionError):
                if client:
                    client.close()
                    client = None
                errors += 1
                if errors >= 2:
                    owner.external = None
                delay = min(15., errors*2)
            owner.stop.wait(delay)
    finally:
        if client:
            client.close()
        owner.external = None
