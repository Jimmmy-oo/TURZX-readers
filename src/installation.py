"""Installation options, font fallbacks and a non-rendering setup probe."""
from functools import lru_cache
from pathlib import Path


def reader_icon():
    path = Path(__file__).with_name("reader.ico")
    return str(path if path.is_file() else path.parent.parent / "_internal" / path.name)


def remote_enabled(directory):
    # Existing portable readers predate Setup and keep their original behavior.
    try:
        return (directory / "jx13.cfg").read_bytes().strip() == b"1"
    except FileNotFoundError:
        return True
    except OSError:
        return False


@lru_cache(maxsize=8)
def system_font(directory, bold=False):
    for name in ("msyhbd.ttc" if bold else "msyh.ttc", "msyh.ttc", "msjh.ttc",
                 "simsun.ttc", "YuGothM.ttc", "malgun.ttf",
                 "segoeuib.ttf" if bold else "segoeui.ttf", "arial.ttf"):
        if (directory / name).is_file():
            return str(directory / name)
    return "segoeui.ttf"


def check_device():
    """Return setup status without drawing, sending commands or touching settings."""
    import turzx_usb as usb
    try:
        paths = usb.interface_paths()
        if not paths:
            return 10
        if len(paths) > 1:
            return 11
        usb.UsbSession().close()
        return 0
    except OSError as exc:
        return 12 if exc.errno in (5, 32) else 13
