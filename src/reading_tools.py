"""Display-only reading preferences. All saved positions refer to the source text."""
from bisect import bisect_right
from dataclasses import dataclass, asdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import os
import re
from PIL import Image, ImageFont
from installation import system_font
from chapters import heading_number

FONTS = Path(os.environ.get("WINDIR",r"C:\Windows"))/"Fonts"
FAMILIES = {"微软雅黑":"msyh.ttc","宋体":"simsun.ttc","楷体":"simkai.ttf",
            "仿宋":"simfang.ttf","黑体":"simhei.ttf","等线":"Deng.ttf"}
FAMILIES = {k:v for k,v in FAMILIES.items() if (FONTS/v).is_file()} or {"系统默认":None}
GAPS = (0,1,2,3,4,5,6)
HEIGHTS = (120,130,140,150,160,170,180,190,200)

@dataclass(frozen=True,slots=True)
class Layout:
    family:str=next(iter(FAMILIES))
    bold:bool=False
    spacing:int=0
    height:int=150
    smart:bool=False
    clean:bool=False
    enhanced:bool=False

    def pitch(self,size):
        return round(size*self.height/100)

    def save(self):
        return asdict(self)

    @classmethod
    def load(cls,values):
        if not isinstance(values,dict):
            return cls()
        choices=dict(family=tuple(FAMILIES),spacing=GAPS,height=HEIGHTS)
        return cls(**{k:values[k] for k,v in cls().save().items()
                      if type(values.get(k)) is type(v) and values[k] in choices.get(k,(False,True))})

DEFAULT=Layout()

@lru_cache(maxsize=2)
def font(size,family):
    filename=FAMILIES.get(family)
    return ImageFont.truetype(str(FONTS/filename) if filename else system_font(FONTS),size,
                              layout_engine=ImageFont.Layout.BASIC)

# Keep only names and widths in the character cache. Evicted faces can be
# closed even if a book contains many scripts or the user changes sizes.
@lru_cache(maxsize=2)
def _backup(size, filename):
    try:
        return ImageFont.truetype(str(FONTS/filename), size, layout_engine=ImageFont.Layout.BASIC)
    except (OSError, ValueError):
        return None


def _candidates(char):
    cp = ord(char)
    # Private-use glyphs are font-specific. Do not turn them into unrelated icons.
    if 0xe000 <= cp <= 0xf8ff or cp >= 0xf0000:
        return ()
    if 0x20000 <= cp <= 0x323af:
        return ("SimsunExtG.ttf", "simsunb.ttf") if cp >= 0x30000 else ("simsunb.ttf", "SimsunExtG.ttf")
    if 0x3400 <= cp <= 0x9fff or 0xf900 <= cp <= 0xfaff:
        return ("msyh.ttc", "simsun.ttc", "msjh.ttc", "NotoSansSC-VF.ttf")
    if 0xac00 <= cp <= 0xd7af or 0x1100 <= cp <= 0x11ff or 0x3130 <= cp <= 0x318f:
        return ("malgun.ttf", "malgunsl.ttf")
    if 0x2000 <= cp <= 0x2bff or 0x1f000 <= cp <= 0x1faff:
        return ("seguisym.ttf", "segoeui.ttf", "malgun.ttf", "msyh.ttc")
    return ("segoeui.ttf", "arial.ttf", "msyh.ttc", "seguisym.ttf")


def _bitmap(face, char):
    mask = face.getmask(char)
    return mask.size, bytes(mask)


def _supported(face, char, width):
    # Probe .notdef on this exact face. Most characters differ in advance
    # alone. Only compare pixels for ambiguous widths; keep no cmap in RAM.
    missing = getattr(face, "_reader_missing", None)
    if missing is None:
        missing = face.getlength("\U0010ffff"), _bitmap(face, "\U0010ffff")
        face._reader_missing = missing
    return width != missing[0] or _bitmap(face, char) != missing[1]


@lru_cache(maxsize=2048)
def glyph(size, family, char):
    primary = font(size, family)
    width = primary.getlength(char)
    if not char.isspace() and not char.isascii() and not _supported(primary, char, width):
        for name in _candidates(char):
            if name == FAMILIES.get(family):
                continue
            other = _backup(size, name)
            if other is not None:
                alt = other.getlength(char)
                if _supported(other, char, alt):
                    return name, alt
    return None, width


OPEN_MARKS = "“‘（《「『【〔〈"
COMPACT_MARKS = OPEN_MARKS + "”’）、，。！？：；》」』】〕〉"


@lru_cache(maxsize=128)
def _mark(size, family, char, bold):
    """Move the ink horizontally into a smaller cell. Keep baseline and scale."""
    name, natural = glyph(size, family, char)
    face = _backup(size, name) if name else font(size, family)
    if face is None or natural < size * .8:
        return natural, 0
    mask, (origin, _) = face.getmask2(char, anchor="ls", stroke_width=int(bold))
    box = mask.getbbox()
    if not box:
        return natural, 0
    left, _, right, _ = box
    ink = right - left
    width = max(size // 2, ink + 2)
    if width >= natural:
        return natural, 0
    # Opening marks lean right, closing marks toward the preceding character.
    pad = width - ink
    near = max(1, round(pad / 3))
    bearing = pad - near if char in OPEN_MARKS else near
    return width, bearing - left - origin


def advance(size, family, char):
    return glyph(size, family, char)[1]


def cell(size, style, char):
    """Face, pen step (including tracking) and drawing offset, shared by wrap and paint."""
    name, width = glyph(size, style.family, char)
    if style.enhanced and char in COMPACT_MARKS:
        width, offset = _mark(size, style.family, char, style.bold)
        # Leave fractional steps intact until painting so two half cells
        # occupy one CJK cell even at odd spacing.
        return name, width + style.spacing / 2, offset
    return name, width + style.spacing, 0


@lru_cache(maxsize=12)
def _baseline(size, family):
    _, top, _, bottom = font(size, family).getbbox("国高永", anchor="ls")
    return (size - top - bottom) // 2


@lru_cache(maxsize=512)
def _optical_drop(size, char):
    # YaHei's short square forms with a wide horizontal foot can sit high.
    face = font(size, "微软雅黑")
    _, top, _, bottom = face.getbbox(char, anchor="ls")
    baseline = _baseline(size, "微软雅黑")
    if (top + baseline >= 2 and bottom + baseline == size - 2
            and bottom - top >= size * .85):
        mask = face.getmask(char)
        return int(sum(bytes(mask)[-2*mask.size[0]:]) >= size * 255)
    return 0


def _stretch(line, size, style, target):
    # Preserve indents, word spacing and compact punctuation pairs. Only
    # distribute a small remainder on long, automatically wrapped CJK rows.
    indent = len(line) - len(line.lstrip())
    gaps = len(line) - indent - 1
    if gaps < 2 or not target or not style.spacing:
        return 0, 0
    if any(c.isascii() or c.isspace() for c in line[indent:]):
        return 0, 0
    width = sum(cell(size, style, c)[1] for c in line) - style.spacing
    if width < target * .88:
        return 0, 0
    return indent, min(2, max(0, target - width) / gaps)


@lru_cache(maxsize=320)
def _ink(size,family,char):
    # Cache small monochrome masks only for individually positioned glyphs.
    mask,offset=font(size,family).getmask2(char,mode="L",anchor="ls")
    return (Image.frombytes("L",mask.size,bytes(mask)) if all(mask.size) else None),offset


def draw_line(draw, xy, line, size, style, color, target=None):
    """One baseline per row, including punctuation, spacing and fallback runs."""
    x, y = xy
    baseline = y + _baseline(size, style.family)
    indent, stretch = _stretch(line, size, style, target) if style.enhanced and target and style.spacing else (0, 0)
    primary = font(size, style.family)
    start = 0
    origin = x
    active = None
    def paint(end):
        face = _backup(size, active) if active else primary
        dx = round(max(0, start-indent) * stretch) if stretch else 0
        dy = 0
        if style.spacing and not active and style.family == "微软雅黑" and "一" <= line[start] <= "鿿":
            dy = _optical_drop(size, line[start])
        if end==start+1 and not active and not style.bold and style.spacing:
            ink,(ox,oy)=_ink(size,style.family,line[start])
            if ink is not None:
                draw.bitmap((round(origin)+dx+ox,baseline+dy+oy),ink,fill=color)
            return
        draw.text((round(origin)+dx,baseline+dy), line[start:end], font=face or primary,
                  fill=color, anchor="ls", stroke_width=int(style.bold))
    for i, char in enumerate(line):
        name, step, shift = cell(size, style, char)
        # Keep fast unspaced font runs intact between individual compact marks.
        if i and (style.spacing or name != active or
                  (style.enhanced and (char in COMPACT_MARKS or line[i-1] in COMPACT_MARKS))):
            paint(i)
            start = i
        if start == i:
            origin = x + shift
        active = name
        x += step
    if line:
        paint(len(line))

def release_fonts():
    _backup.cache_clear()
    font.cache_clear()
    glyph.cache_clear()
    _mark.cache_clear()
    _baseline.cache_clear()
    _optical_drop.cache_clear()
    _ink.cache_clear()

URL=re.compile(r"(?i)(?:(?:https?://|www\.)[a-z0-9_-]+(?:\.[a-z0-9_-]+)*|(?<![\w.])[a-z0-9-]+\.(?:com|net|org|cn|cc|me|top)\b)(?::\d+)?(?:[/?#][a-z0-9%&=._/?#~+:@-]*)?")
AD=re.compile(r"^(?:[【\[（(★☆*]*\s*)?(?:请(?:大家)?(?:记住|收藏)(?:本站|本书网址|本网站)|本站(?:永久|最新)?(?:域名|网址)|最新网址|手机(?:用户请访问|阅读地址)|更多(?:精彩)?(?:小说|好书)(?:尽在|请访问)|本书(?:由|来自).{0,24}(?:整理|下载|首发)|(?:关注|搜索)(?:微信)?公众号|加(?:入)?(?:书友|读者|小说|QQ)群[:：\s\d]|(?:无弹窗|全文免费)阅读(?:请|尽在)|天才一秒记住本站)",re.I)
MASK=(1<<64)-1

def cleaned(text,enabled):
    if not enabled:
        return text,None
    if len(text)<200 and AD.match(text.strip()):
        return "",None
    if "." not in text and "://" not in text:
        return text,None
    indices=[]
    last=0
    for match in URL.finditer(text):
        indices.extend(range(last,match.start()))
        last=match.end()
    if not last:
        return text,None
    indices.extend(range(last,len(text)))
    return "".join(text[i] for i in indices),indices

def duplicates(path,encoding,items,stop,rule="chapter"):
    """Only skip matching chapter numbers with identical, nonempty normalized bodies."""
    if len(items)==len({c.number for c in items}):
        return ()
    seen=set()
    spans=[]
    i=-1
    def finish(end):
        if i>=0 and count:
            key=(items[i].number,digest.digest())
            if key in seen:
                spans.append((items[i].offset,end))
            seen.add(key)
    with path.open(encoding=encoding) as f:
        at_start=True
        while not stop.is_set():
            line=f.readline(8192)
            if not line:
                finish(f.tell())
                break
            if at_start and heading_number(line,rule) is not None and i+1<len(items):
                finish(items[i+1].offset)
                i+=1
                count=0
                digest=sha256()
            elif i>=0:
                data=cleaned(line.strip(),True)[0].strip()
                if data:
                    digest.update(data.encode("utf-8")+b"\n")
                    count+=1
            at_start=line.endswith("\n")
    return tuple(spans)

def paragraph_start(book,cookie,encoding):
    pos=cookie&MASK
    if not pos:
        return True
    raw=book.buffer
    raw.seek(max(0,pos-2))
    prev=raw.read(min(2,pos))
    book.seek(cookie)
    if encoding=="utf-16":
        return pos==2 or prev in (b"\n\0",b"\0\n",b"\r\0",b"\0\r")
    return prev.endswith((b"\n",b"\r"))

def read_window(path,encoding,offset,size,limit,style,skips,wrap,rule="chapter",*,soft=None):
    lines,positions=[],[]
    with path.open(encoding=encoding) as book:
        book.seek(offset)
        start=paragraph_start(book,offset,encoding)
        skip=0
        while len(lines)<limit:
            cookie=book.tell()
            while skip<len(skips) and (skips[skip][1]&MASK) <= (cookie&MASK):
                skip+=1
            if skip<len(skips) and (skips[skip][0]&MASK) <= (cookie&MASK):
                book.seek(skips[skip][1])
                start=True
                continue
            raw=book.readline(8192)
            if not raw:
                break
            content=raw.rstrip("\n").replace("\t","\u3000")
            text,mapping=cleaned(content,style.clean)
            indent=''
            leading=0
            if style.smart and start:
                leading=len(text)-len(text.lstrip())
                text=text[leading:]
                if text and heading_number(text,rule) is None:
                    indent="\u3000\u3000"
            if not text.strip() and (style.smart or text!=content):
                start=raw.endswith("\n")
                continue
            value=indent+text
            book.seek(cookie)
            used=index=0
            while len(lines)<limit:
                positions.append(book.tell())
                line,index=wrap(value,index,size,style) if value else ("",0)
                lines.append(line.rstrip())
                if soft is not None:
                    soft.append(index < len(value))
                if index>=len(value):
                    book.read(len(raw)-used)
                    break
                orig=index-len(indent)+leading
                pos=mapping[orig] if mapping is not None else orig
                book.read(pos-used)
                used=pos
            start=raw.endswith("\n")
    return lines,positions

def chapter_fraction(offset,bounds,total,finished):
    pos=offset&MASK
    index=bisect_right(bounds,pos)-1
    if index<0:
        return None
    left=bounds[index]
    right=bounds[index+1] if index+1<len(bounds) else total
    if finished:
        return 1.
    return min(1.,max(0.,(pos-left)/max(1,right-left)))
