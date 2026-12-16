"""Display-only reading preferences. All saved positions refer to the source text."""
from bisect import bisect_right
from dataclasses import dataclass, asdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import os
import re
from PIL import ImageFont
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

@lru_cache(maxsize=8)
def font(size,family):
    filename=FAMILIES.get(family)
    return ImageFont.truetype(str(FONTS/filename) if filename else system_font(FONTS),size,
                              layout_engine=ImageFont.Layout.BASIC)

@lru_cache(maxsize=8192)
def advance(size,family,char):
    return font(size,family).getlength(char)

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

def read_window(path,encoding,offset,size,limit,style,skips,wrap,rule="chapter"):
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
