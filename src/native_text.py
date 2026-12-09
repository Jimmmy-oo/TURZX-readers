"""Draw vendor text using the Windows point units and line metrics."""
import atexit
import ctypes as C
from ctypes import wintypes as W
from functools import lru_cache
from pathlib import Path
from threading import RLock
import math

from PIL import Image

# Only fonts referenced by the supported 8.8-inch themes.
THEME_FONTS = {
    "alien encounters": "ALIEN-ENCOUNTERS-REGULAR.TTF",
    "garamond 3 lt std": "Garamond3LTStd.otf",
    "geforce": "GeForce-Bold.ttf",
    "harmonyos sans medium": "HarmonyOS_Sans_Medium.ttf",
    "helveticaneuelt pro 33 thex": "HelveticaNeueLTPro-ThEx_1.otf",
    "helveticaneuelt pro 35 th": "HelveticaNeueLTPro-Th.otf",
    "helveticaneuelt pro 45 lt": "HelveticaNeueLTPro-Lt.otf",
    "helveticaneuelt pro 55 roman": "HelveticaNeueLTPro-Roman.otf",
    "helveticaneuelt pro 63 mdex": "HelveticaNeueLTPro-MdEx.otf",
    "helveticaneuelt pro 65 md": "HelveticaNeueLTPro-Md.otf",
    "helveticaneuelt pro 93 blkex": "HelveticaNeueLTPro-BlkEx_1.otf",
    "helveticaneuelt pro 95 blk": "HelveticaNeueLTPro-Blk.otf",
    "i fink u freeky": "i_fink_u_freeky.ttf",
    "just bubble": "JustBubble.ttf",
    "kumbh sans": "KumbhSans-Regular.ttf",
    "kumbh sans black": "KumbhSans-Black.ttf",
    "kumbh sans semibold": "KumbhSans-SemiBold.ttf",
    "perrygothic": "PERRYGOT.TTF",
    "quantum": "Quantum.otf",
    "race space regular 1": "RACESPACEREGULAR.otf",
    "思源黑体 cn bold": "思源黑体BLOD.ttf",
    "源泉圓體 ttf heavy": "GENSENMARUGOTHICTW-HEAVY.TTF",
}
PTR = C.c_void_p
OUT = C.POINTER(PTR)
REAL = C.c_float
ARGB32 = 0x26200A
RENDER_LOCK = RLock()


class Startup(C.Structure):
    _fields_ = [("version", W.UINT), ("callback", PTR),
                ("no_thread", W.BOOL), ("no_codecs", W.BOOL)]


class Rect(C.Structure):
    _fields_ = [(key, REAL) for key in ("x", "y", "width", "height")]


class NativeText:
    def __init__(self):
        self.dll = C.WinDLL("gdiplus")
        self.token = C.c_size_t()
        self.call("GdiplusStartup", (C.POINTER(C.c_size_t), C.POINTER(Startup), PTR),
                  C.byref(self.token), C.byref(Startup(1)), None)
        self.families = {}
        self.collections = {}
        self.measure_buffer = (C.c_ubyte * 4)()
        self.measure_bitmap, self.measure_graphics = self.surface(1, 1, self.measure_buffer)
        atexit.register(self.close)

    def call(self, name, types, *args):
        fn = getattr(self.dll, name)
        fn.argtypes, fn.restype = types, C.c_int
        status = fn(*args)
        if status:
            raise OSError(f"GDI+ {name} ({status})")

    def release(self, name, handle):
        if handle:
            self.call(name, (PTR,), handle)

    def surface(self, width, height, buffer):
        bitmap, graphics = PTR(), PTR()
        self.call("GdipCreateBitmapFromScan0", (C.c_int, C.c_int, C.c_int, C.c_int, PTR, OUT),
                  width, height, width * 4, ARGB32, C.cast(buffer, PTR), C.byref(bitmap))
        try:
            self.call("GdipBitmapSetResolution", (PTR, REAL, REAL), bitmap, 96, 96)
            self.call("GdipGetImageGraphicsContext", (PTR, OUT), bitmap, C.byref(graphics))
        except OSError:
            self.release("GdipDisposeImage", bitmap)
            raise
        return bitmap, graphics

    def font_family(self, directory, requested):
        filename = THEME_FONTS.get(requested.casefold())
        path = directory / filename if filename else None
        if path and path.is_file():
            family = self.families.get(path)
            if family is None:
                collection, family, found = PTR(), PTR(), C.c_int()
                self.call("GdipNewPrivateFontCollection", (OUT,), C.byref(collection))
                try:
                    self.call("GdipPrivateAddFontFile", (PTR, W.LPCWSTR), collection, str(path))
                    self.call("GdipGetFontCollectionFamilyList", (PTR, C.c_int, OUT, C.POINTER(C.c_int)),
                              collection, 1, C.byref(family), C.byref(found))
                    if found.value != 1:
                        raise OSError(f"字体没有可加载的样式：{filename}")
                    # The collection owns the returned family pointer.
                    owned = PTR()
                    self.call("GdipCloneFontFamily", (PTR, OUT), family, C.byref(owned))
                    family = owned
                except OSError:
                    self.call("GdipDeletePrivateFontCollection", (OUT,), C.byref(collection))
                    raise
                self.collections[path], self.families[path] = collection, family
            return family
        names = {"微软雅黑": "Microsoft YaHei", "bahnschrift semibold": "Bahnschrift SemiBold",
                 "arial": "Arial"}
        family_name = names.get(requested.casefold(), "Microsoft YaHei")
        if family_name not in self.families:
            family = PTR()
            try:
                self.call("GdipCreateFontFamilyFromName", (W.LPCWSTR, PTR, OUT),
                          family_name, None, C.byref(family))
            except OSError:
                self.call("GdipCreateFontFamilyFromName", (W.LPCWSTR, PTR, OUT),
                          "Arial", None, C.byref(family))
            self.families[family_name] = family
        return self.families[family_name]

    def sprite(self, directory, family_name, size, bold, align, ink, value):
        family = self.font_family(directory, family_name)
        font, format_, brush, bitmap, graphics = (PTR() for _ in range(5))
        # GDI+ expects UTF-16 lengths even for non-BMP glyphs.
        length = len(value.encode("utf-16-le")) // 2
        try:
            try:
                self.call("GdipCreateFont", (PTR, REAL, C.c_int, C.c_int, OUT),
                          family, size, int(bold), 3, C.byref(font))
            except OSError:
                if not bold:
                    raise
                self.call("GdipCreateFont", (PTR, REAL, C.c_int, C.c_int, OUT),
                          family, size, 0, 3, C.byref(font))
            self.call("GdipCreateStringFormat", (C.c_int, W.WORD, OUT), 0, 0, C.byref(format_))
            extent = Rect()
            origin = Rect()
            self.call("GdipMeasureString", (PTR, W.LPCWSTR, C.c_int, PTR, C.POINTER(Rect), PTR,
                                          C.POINTER(Rect), PTR, PTR),
                      self.measure_graphics, value, length, font, C.byref(origin), format_,
                      C.byref(extent), None, None)
            padding = max(16, math.ceil(size / 3))
            width = min(8192, math.ceil(extent.width) + 2 * padding)
            height = min(2048, math.ceil(extent.height) + 2 * padding)
            buffer = (C.c_ubyte * (4 * width * height))()
            bitmap, graphics = self.surface(width, height, buffer)
            self.call("GdipSetTextRenderingHint", (PTR, C.c_int), graphics, 3)
            self.call("GdipSetStringFormatAlign", (PTR, C.c_int), format_, align)
            anchor_x = (padding, width // 2, width - padding)[align]
            origin = Rect(anchor_x, padding, 0, 0)
            red, green, blue, alpha = ink
            argb = (alpha << 24) | (red << 16) | (green << 8) | blue
            self.call("GdipCreateSolidFill", (C.c_uint32, OUT), argb, C.byref(brush))
            self.call("GdipDrawString", (PTR, W.LPCWSTR, C.c_int, PTR, C.POINTER(Rect), PTR, PTR),
                      graphics, value, length, font, C.byref(origin), format_, brush)
            tile = Image.frombytes("RGBA", (width, height), bytes(buffer), "raw", "BGRA")
            bounds = tile.getbbox()
            if bounds:
                return tile.crop(bounds), bounds[0] - anchor_x, bounds[1] - padding
            return None
        finally:
            for api, handle in (("GdipDeleteGraphics", graphics), ("GdipDisposeImage", bitmap),
                                ("GdipDeleteBrush", brush), ("GdipDeleteStringFormat", format_),
                                ("GdipDeleteFont", font)):
                self.release(api, handle)

    def close(self):
        self.release("GdipDeleteGraphics", self.measure_graphics)
        self.release("GdipDisposeImage", self.measure_bitmap)
        for family in self.families.values():
            self.release("GdipDeleteFontFamily", family)
        for collection in self.collections.values():
            self.call("GdipDeletePrivateFontCollection", (OUT,), C.byref(collection))
        shutdown = self.dll.GdiplusShutdown
        shutdown.argtypes, shutdown.restype = (C.c_size_t,), None
        shutdown(self.token)


@lru_cache(maxsize=1)
def native_text():
    return NativeText()


@lru_cache(maxsize=128)
def text_sprite(directory, family, size, bold, align, ink, value):
    with RENDER_LOCK:
        return native_text().sprite(directory, family, size, bold, align, ink, value)


def draw_text(image, xy, directory: Path, family, size, bold, align, ink, value):
    result = text_sprite(directory, family, size, bold, align, ink, value)
    if result:
        tile, dx, dy = result
        image.alpha_composite(tile, (xy[0] + dx, xy[1] + dy))
