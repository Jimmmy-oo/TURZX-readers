"""Shared timed lyrics for LX Music and Windows music sessions. Timings in seconds."""
from bisect import bisect_right
import json
import math
import re
import threading
import time

STAMP = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]")
WORD = re.compile(r"<(\d{1,8}),(\d{1,8})>([^<]*)")


def parse(text):
    offset = re.search(r"\[offset:([+-]?\d{1,8})\]", text, re.I)
    shift = int(offset[1]) / 1000 if offset else 0
    lines = {}
    for raw in text.splitlines():
        stamps = list(STAMP.finditer(raw))
        if not stamps:
            continue
        body = raw[stamps[-1].end():].strip()
        words = []
        n = 0
        for a, b, part in WORD.findall(body):
            words.append((int(a)/1000, int(b)/1000, n, len(part)))
            n += len(part)
        body = re.sub(r"<\d+,\d+>", "", body)
        for stamp in stamps:
            start = 60 * int(stamp[1]) + float(stamp[2].replace(":", ".")) - shift
            if start not in lines or not lines[start][0]:
                lines[start] = (body, words)
    return [(t, *lines[t]) for t in sorted(lines)]


def caption(lines, pos, duration):
    i = bisect_right(lines, pos, key=lambda row: row[0]) - 1
    if i < 0:
        return None
    start, text, words = lines[i]
    if not text:
        return None
    elapsed = pos - start
    end = lines[i+1][0] if i+1 < len(lines) else duration
    following = next((lines[k][1] for k in range(i+1,len(lines)) if lines[k][1]), "")
    if words:
        j = bisect_right(words, elapsed, key=lambda w: w[0]) - 1
        count = 0
        if j >= 0:
            a, b, n, size = words[j]
            count = n + size * min(1, (elapsed-a)/max(.001, b))
    else:
        count = len(text) * min(1, elapsed / max(.1, end-start if end > start else 5))
    return text, following, round(count, 2)


FIELDS = "status,name,singer,progress,duration,playbackRate,lyricLineText,lyric,lxlyric,tlyric,albumName,picUrl"


def events(response):
    field = ""
    while True:
        limit = 3_000_000 if field=="picUrl" else 524288
        line = response.readline(limit+1)
        if not line:
            raise EOFError
        if len(line)>limit:
            if field=="picUrl":
                while line and not line.endswith(b"\n"):
                    line=response.readline(65536)
                field=""
                continue
            raise ValueError("LX event too large")
        if line.startswith(b"event:"):
            field = line[6:].strip().decode("ascii")
        elif line.startswith(b"data:") and field in FIELDS.split(","):
            yield field, json.loads(line[5:])
            field = ""


class Track:
    def __init__(self):
        self.name = self.singer = self.line = self.status = ""
        self.plain = self.lines = []
        self.translation = []
        self.cover = self.album = ""
        self.enhanced = False
        self.source = "洛雪音乐"
        self.estimated = self.manual = False
        self.pos = self.duration = 0.
        self.rate = 1.
        self.seek_until = 0.
        self.when = time.monotonic()

    def position(self, now):
        moving = self.status == "playing"
        pos = self.pos + (now-self.when)*self.rate if moving else self.pos
        return max(0., min(self.duration or pos, pos))

    def update(self, field, value):
        now = time.monotonic()
        if field in ("progress", "duration", "playbackRate"):
            number = float(value or 0)
            if not math.isfinite(number) or not 0 <= number <= 864000:
                raise ValueError("invalid time")
            if field == "duration":
                self.duration = number
            elif field == "progress":
                if abs(number-self.position(now))>.65:
                    self.seek_until=now+.4
                self.pos, self.when = number, now
            else:
                self.pos, self.when, self.rate = self.position(now), now, number or 1
            return
        if not isinstance(value, str):
            return
        if field == "status":
            self.pos, self.when, self.status = self.position(now), now, value
        elif field == "name" and value != self.name:
            self.name, self.line, self.lines, self.enhanced = value, "", [], False
            self.plain = []
            self.translation = []
            self.cover = self.album = ""
            self.pos, self.when = 0., now
        elif field == "picUrl":
            self.cover = value if value.startswith("data:image/") else ""
        elif field == "albumName":
            self.album = value
        elif field == "tlyric":
            self.translation = parse(value)
        elif field == "singer":
            self.singer = value
        elif field == "lyricLineText":
            self.line = value
        elif field == "lyric":
            self.plain = parse(value)
            if not self.enhanced:
                self.lines = self.plain
        elif field == "lxlyric":
            rows = parse(value)
            self.enhanced = bool(rows)
            self.lines = rows or self.plain

    def details(self, pos):
        prev = translated = ""
        phase = 1.
        rows = self.lines
        i = bisect_right(rows,pos,key=lambda row:row[0])-1
        if i >= 0:
            start = rows[i][0]
            if i:
                prev = rows[i-1][1]
                if time.monotonic()>=self.seek_until:
                    phase = min(1.,max(0.,(pos-start)/.32))
            translations = self.translation
            j = bisect_right(translations,start,key=lambda row:row[0])
            match = min(translations[max(0,j-1):j+1],key=lambda row:abs(row[0]-start),default=None)
            if match and abs(match[0]-start)<=.45 and match[1]!=rows[i][1]:
                translated = match[1]
        return self.cover,self.album,translated,prev,phase

    def view(self, delay=0.):
        pos = self.position(time.monotonic())
        words = caption(self.lines, pos-delay, self.duration) if self.lines else None
        if not self.lines and self.line:
            words = self.line, "", len(self.line)
        return self.status, self.name, self.singer, pos, self.duration, words


def HTTPConnection(*args, **kwargs):
    # Avoid loading the networking stack in monitoring and reading modes.
    from http.client import HTTPConnection as connect
    return connect(*args, **kwargs)


class Lyrics:
    def __init__(self):
        self.worker = self.sock = self.track = None
        self.media_worker = self.external = None
        self.offsets = {}
        self.folder = ""
        self.cloud_enabled = False
        self.stop = threading.Event()
        self.enabled = False
        self.with_art = False

    def disable(self):
        self.enabled = False
        self.with_art = False
        self.external = None
        self.restart_lx(False)

    def restart_lx(self, with_art):
        self.with_art = with_art
        self.track = None
        sock, self.sock = self.sock, None
        if sock:
            try:
                sock.shutdown(2)
            except OSError:
                pass

    def configure(self, settings):
        values = settings.get("lyric_delays_ms")
        if isinstance(values, dict):
            self.offsets = {k:v for k,v in values.items() if isinstance(k,str)
                            and len(k)<=40 and type(v) is int and -10000<=v<=10000}
        folder = settings.get("lyric_folder")
        self.folder = folder if isinstance(folder,str) else ""
        self.cloud_enabled = settings.get("cloud_song_lyrics") is True

    def selected(self):
        local, other = self.track, self.external
        if local and local.status == "playing":
            return local
        if other and (other.status == "playing" or not local or local.status != "paused"):
            return other
        return local

    def source(self):
        track = self.selected()
        return track.source if track else "通用"

    def offset(self, source):
        return self.offsets.get(source, self.offsets.get("通用", 0))

    def adjust(self, source, delta):
        value = self.offset(source) + delta if delta else 0
        self.offsets[source] = max(-10000, min(10000, value))

    def synchronize(self, track, position):
        if (track is not self.selected() or not track or not track.estimated or
                not 0 <= position <= (track.duration or 86400)):
            return False
        track.manual = True
        track.update("progress", position)
        return True

    def snapshot(self):
        self.enabled = True
        if self.worker is None or not self.worker.is_alive():
            self.worker = threading.Thread(target=self.subscribe, daemon=True)
            self.worker.start()
        if self.media_worker is None or not self.media_worker.is_alive():
            from player_sessions import watch
            self.media_worker = threading.Thread(target=watch, args=(self,), daemon=True, name="MusicSession")
            self.media_worker.start()
        track = self.selected()
        delay = self.offset(track.source)/1000 if track else 0
        return track, delay, track.view(delay) if track else ("", "", "", 0, 0, None)

    def view(self):
        return self.snapshot()[2]

    def music(self):
        if not self.with_art:
            self.restart_lx(True)
        track, delay, view = self.snapshot()
        return view, track.details(view[3]-delay) if track and view[1]==track.name else None

    def current(self):
        if self.with_art:
            self.restart_lx(False)
        view = self.view()
        return view[-1] if view[0] == "playing" else None

    def subscribe(self):
        from http.client import HTTPException
        delay = 1
        while self.enabled and not self.stop.is_set():
            conn = HTTPConnection("127.0.0.1", 23330, timeout=2)
            try:
                fields=FIELDS if self.with_art else FIELDS.partition(",tlyric")[0]
                conn.request("GET", "/subscribe-player-status?filter=" + fields)
                with conn.getresponse() as response:
                    if response.status != 200 or not self.enabled or self.with_art != (fields==FIELDS):
                        raise ValueError("LX unavailable")
                    self.sock = conn.sock or getattr(getattr(getattr(response,"fp",None),"raw",None),"_sock",None)
                    if self.sock:
                        self.sock.settimeout(45)
                    state = Track()
                    for field, value in events(response):
                        if not self.enabled or self.stop.is_set() or self.with_art != (fields==FIELDS):
                            return
                        state.update(field, value)
                        self.track = state
                        delay = 1
            except (EOFError, HTTPException, OSError, ValueError, TypeError, OverflowError, RecursionError):
                pass
            finally:
                self.sock = self.track = None
                conn.close()
            if self.enabled:
                if fields != (FIELDS if self.with_art else FIELDS.partition(",tlyric")[0]):
                    continue
                self.stop.wait(delay)
                delay = min(4, 2*delay)
