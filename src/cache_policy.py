"""Bound generated caches only. Never descend into imported books, themes or SD."""
from pathlib import Path
import re
import stat
import time

BOOK = re.compile(r"[a-f0-9]{64}\.(?:json|txt)")
THEME = re.compile(r"(?:theme-[a-f0-9]{20}\.h264|reader-(?:(?:full|read-left|read-right)-(?:flip|normal)|theme-[a-f0-9]{20})-[a-f0-9]{14}\.h264\.mp4)")
MIB = 1024*1024


def trim(folder, pattern, limit, protected):
    try:
        if folder.is_symlink() or folder.is_junction():
            return
        entries = list(folder.iterdir())
    except OSError:
        return
    files = []
    for path in entries:
        if not pattern.fullmatch(path.name):
            continue
        try:
            info = path.lstat()
            if stat.S_ISREG(info.st_mode) and not path.is_symlink():
                files.append((info.st_mtime_ns, path, info.st_size))
        except OSError:
            continue
    size = sum(n for _,_,n in files)
    cutoff = time.time_ns() - 86400*10**9
    for stamp, path, n in sorted(files):
        if size <= limit:
            return
        if stamp >= cutoff or path in protected:
            continue
        try:
            if path.lstat().st_mtime_ns == stamp:
                path.unlink()
                size -= n
        except OSError:
            pass


def prune(themes, books, current, asset):
    protected = {p for p in (current,asset) if isinstance(p,Path)}
    trim(themes, THEME, 256*MIB, protected)
    trim(books, BOOK, 128*MIB, protected)
