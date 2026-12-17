"""Re-use compressed foreground rows. Firmware 0029 still receives one full PNG."""
from hashlib import sha256
import struct
import zlib

from PIL import Image, ImageDraw
import theme_panel
from music_panel import banner

HEIGHT = 480
ROW = 1 + HEIGHT*4
MOD = 65521


def chunk(kind, data):
    return (struct.pack(">I",len(data)) + kind + data
            + struct.pack(">I",zlib.crc32(data,zlib.crc32(kind))))


def pack(image, flip, level=1):
    """A screen column becomes a PNG row. End on a byte-aligned DEFLATE boundary."""
    rotate = Image.Transpose.ROTATE_270 if flip else Image.Transpose.ROTATE_90
    codec = zlib.compressobj(level, wbits=-15)
    parts, checksum = [], 1
    for start in range(0,image.width,96):
        end = min(image.width, start+96)
        x, right = (start,end) if flip else (image.width-end,image.width-start)
        source = image if x == 0 and right == image.width else image.crop((x,0,right,HEIGHT))
        strip = source.transpose(rotate)
        data = strip.tobytes("raw","RGBA",ROW)
        if any(data[ROW-1::ROW]):
            raise ValueError("PNG row padding")
        # Prefix each row with filter 0, using PIL's zero stride padding.
        for buf in (b"\0",memoryview(data)[:-1]):
            parts.append(codec.compress(buf))
            checksum = zlib.adler32(buf,checksum)
    parts.append(codec.flush(zlib.Z_FULL_FLUSH))
    return b"".join(parts), checksum, image.width*ROW


def join(parts, flip):
    # Concatenate independent blocks within one zlib stream. The final
    # empty fixed-Huffman block sets BFINAL, followed by the combined Adler32.
    a,b,length = 1,0,0
    data = [b"\x78\x01"]
    for packet, checksum, size in (parts if flip else reversed(parts)):
        b = (b + (checksum>>16) + size*(a-1)) % MOD
        a = (a + (checksum & 65535) - 1) % MOD
        length += size
        data.append(packet)
    if length != 1920*ROW:
        raise ValueError("Invalid foreground dimensions")
    data.append(b"\x03\x00"+struct.pack(">I",b<<16|a))
    header = struct.pack(">IIBBBBB",HEIGHT,1920,8,6,0,0,0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",header)
            + chunk(b"IDAT",b"".join(data)) + chunk(b"IEND",b""))


def reading_metrics(metrics, lyrics):
    if metrics is None:
        return None
    return (metrics.cpu, metrics.ram, metrics.gpu, metrics.ram_used, metrics.ram_total,
            metrics.vram_used, metrics.vram_total, metrics.gpu_temp,
            None if lyrics else metrics.gpu_name)


class Strips:
    """Keep only the last compressed foreground for a single output, never raw pages."""
    def __init__(self):
        self.clear()

    def clear(self):
        self.cache = {}

    def blocks(self, image, flip):
        # Hash unrotated pixels including RGB under transparent alpha. Equal strips
        # bypass both rotation and compression. Direction changes invalidate them.
        updated = {}
        parts = []
        size = 0
        for x in range(0, image.width, 64):
            strip = image.crop((x, 0, min(x+64, image.width), HEIGHT))
            digest = sha256(strip.tobytes()).digest()
            key = (flip, strip.width, digest)
            block = self.cache.get(key) or updated.get(key)
            if block is None:
                block = pack(strip, flip)
            size += len(block[0])
            if size > 524288:
                self.clear()
                raise ValueError("Foreground too large for strip cache")
            updated[key] = block
            parts.append(block)
        self.cache = updated
        return parts

    def encode(self, image, flip, fallback):
        if image.mode == "RGBA" and image.size == (1920, HEIGHT):
            try:
                png = join(self.blocks(image, flip), flip)
                if len(png) <= 524288:
                    return png
            except (ValueError, zlib.error):
                pass
        self.clear()
        return fallback(image, flip)


class Layers:
    def __init__(self):
        self.strips = Strips()
        self.clear()

    def clear(self):
        self.strips.clear()
        self.clear_dial()

    def clear_dial(self):
        self.page_key = self.dial_key = self.line_key = None
        self.page = self.body = self.band = self.line = None

    def encode(self, metrics, flip, lyrics, notice, fallback, book=None, page_factory=None,
               *, static_caption=False, group=None, widgets=None):
        if not book and not lyrics:
            self.clear()
            return fallback()
        try:
            data = self.compose(metrics,flip,lyrics,notice,book,page_factory,static_caption,group,widgets)
            if len(data) <= 524288:
                return data
        except (ValueError,zlib.error):
            pass
        self.clear()
        return fallback()

    def compose(self, metrics, flip, lyrics, notice, book, page_factory, static_caption=False, group=None, widgets=None):
        width = 1280 if book else 1920
        if book:
            key = (book[:3],book[4:],flip)
            if self.page_key != key:
                self.page = pack(page_factory(*book[:3],*book[4:]),flip,3)
                self.page_key = key
        else:
            self.page_key = self.page = None

        visible = reading_metrics(metrics, lyrics) if book else metrics
        # Only timed lyrics need an uncompressed strip for word highlighting.
        animated = bool(lyrics) and not static_caption
        rest = ("",lyrics[1],0) if animated else lyrics
        key = (width,flip,visible,notice,animated,rest,group,widgets.serial if widgets else None)
        if key != self.dial_key:
            dial = Image.new("RGBA",(width,HEIGHT))
            theme_panel.draw_dial(dial,0,width,metrics,None,background=False,lyrics=rest,group=group)
            if widgets:
                widgets.draw(dial)
            banner(dial,notice,width//2)
            split = (352 if book else 640) if animated else 0
            self.band = dial.crop((0,0,split,HEIGHT)) if split else None
            self.line = self.line_key = None
            self.body = self.strips.blocks(dial.crop((split,0,width,HEIGHT)) if split else dial,flip)
            self.dial_key = key

        parts = self.body.copy()
        if animated:
            line = (lyrics[0],lyrics[2])
            if self.line_key != line:
                layer = self.band.copy()
                theme_panel.current_lyric(ImageDraw.Draw(layer),0,width,*line)
                self.line = pack(layer,flip)
                self.line_key = line
            parts.insert(0,self.line)
        if book:
            parts.insert(len(parts) if book[3]=="右侧" else 0,self.page)
        return join(parts,flip)
