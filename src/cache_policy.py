"""Bound generated caches only. Never descend into imported books, themes or SD."""
from pathlib import Path
import re
import stat
import time
import threading

_usage_lock=threading.Lock()

BOOK = re.compile(r"[a-f0-9]{64}\.(?:json|txt)")
THEME = re.compile(r"(?:theme-[a-f0-9]{20}\.h264|reader-(?:(?:full|read-left|read-right)-(?:flip|normal)|theme-[a-f0-9]{20})-[a-f0-9]{14}\.h264\.mp4)")
MIB = 1024*1024


def touch(path):
    # Generated cache timestamps are also fingerprint inputs. Do not touch the
    # media itself: keep a bounded table of coarse usage times beside it.
    import json
    if not (BOOK.fullmatch(path.name) or THEME.fullmatch(path.name)):
        return
    folder = path.parent
    try:
        if folder.is_symlink() or folder.is_junction():
            return
        with _usage_lock:
            table = usage(folder)
            now = int(time.time())
            if now - table.get(path.name, 0) < 3600:
                return
            table[path.name] = now
            if len(table)>2048:
                table=dict(sorted(table.items(), key=lambda kv:kv[1])[-2048:])
            import tempfile
            tmp=None
            try:
                with tempfile.NamedTemporaryFile('w',dir=folder,delete=False) as f:
                    tmp=Path(f.name)
                    json.dump(table,f)
                tmp.replace(folder/'.cache-usage')
            finally:
                if tmp:
                    tmp.unlink(missing_ok=True)
    except OSError:
        pass


def usage(folder):
    import json
    try:
        src = folder/'.cache-usage'
        if src.stat().st_size <= 256*1024 and not src.is_symlink():
            data=json.loads(src.read_text('utf8'))
            if isinstance(data,dict):
                now=int(time.time())
                return {k:v for k,v in data.items() if type(v) is int and 0<v<=now}
    except (OSError,ValueError,RecursionError):
        pass
    return {}


def trim(folder, pattern, limit, protected):
    try:
        if folder.is_symlink() or folder.is_junction():
            return
        entries = list(folder.iterdir())
    except OSError:
        return
    last = usage(folder)
    files = []
    for path in entries:
        if not pattern.fullmatch(path.name):
            continue
        try:
            info = path.lstat()
            if stat.S_ISREG(info.st_mode) and not path.is_symlink():
                files.append((max(info.st_mtime_ns,last.get(path.name,0)*10**9),path,info.st_size,info.st_mtime_ns))
        except OSError:
            continue
    size = sum(n for _,_,n,_ in files)
    cutoff = time.time_ns() - 86400*10**9
    for stamp, path, n, modified in sorted(files):
        if size <= limit:
            return
        if stamp >= cutoff or path in protected:
            continue
        try:
            with _usage_lock:
                info=path.lstat()
                if (info.st_mtime_ns==modified and info.st_size==n and stat.S_ISREG(info.st_mode)
                        and usage(folder).get(path.name,0)*10**9 < cutoff):
                    path.unlink()
                    size -= n
        except OSError:
            pass


def prune(themes, books, current, asset):
    protected = {p for p in (current,asset) if isinstance(p,Path)}
    trim(themes, THEME, 256*MIB, protected)
    trim(books, BOOK, 128*MIB, protected)
