"""Local plain-text reading copy and small chapter index for reflowable books."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
from cache_policy import touch
from chapters import Chapter, ORDINAL, heading_number


def key(path, signature, encoding):
    return sha256(json.dumps([str(path), list(signature), encoding, 3]).encode()).hexdigest()


def chapter_index(folder, path, text, encoding, signature, stop, scan, *, rule=None):
    cache_id = encoding if rule is None else f"{encoding}:txt-v1:{rule}"
    target = folder/(key(path,signature,cache_id)+".json")
    try:
        if target.stat().st_size < 8_000_000:
            entries = json.loads(target.read_text(encoding="utf8"))
            if isinstance(entries,list) and all(isinstance(e,list) and len(e)==3 and
                    type(e[0]) is int and type(e[1]) is int and 0<=e[1]<2**128
                    and isinstance(e[2],str) and len(e[2])<=120 for e in entries):
                touch(target)
                return [Chapter(*e) for e in entries]
    except (OSError,ValueError,RecursionError):
        pass
    result = scan(text, encoding, stop)
    if not stop.is_set():
        try:
            folder.mkdir(exist_ok=True, parents=True)
            with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=folder,delete=False) as f:
                json.dump([[c.number,c.offset,c.title] for c in result],f,ensure_ascii=False)
            os.replace(f.name,target)
        except OSError:
            pass
    return result


def epub(folder, path, signature):
    from zipfile import ZipFile, BadZipFile
    from xml.etree import ElementTree as ET
    from html.parser import HTMLParser
    from urllib.parse import unquote, urlsplit
    import posixpath
    import zlib

    class Text(HTMLParser):
        def __init__(self):
            super().__init__()
            self.hidden = 0
            self.parts = []
            self.heading = ""
            self.head = False

        def handle_starttag(self, tag, attrs):
            tag = tag.split(":")[-1]
            if tag in ("head","script","style","svg","noscript"):
                self.hidden += 1
            if self.hidden:
                return
            if tag in ("p","section","br","div","h1","h2","h3","li","tr","hr","blockquote","pre"):
                self.parts.append("\n")
            if tag in ("h1","h2","h3") and not self.heading:
                self.head = True

        def handle_endtag(self,tag):
            tag = tag.split(":")[-1]
            if tag in ("head","script","style","svg","noscript"):
                self.hidden = max(0,self.hidden-1)
            if tag in ("h1","h2","h3"):
                self.head = False
            if tag in ("p","div","li","h1","h2","h3","section","tr"):
                self.parts.append("\n")

        def handle_data(self,data):
            if not self.hidden:
                self.parts.append(data)
                if self.head:
                    self.heading += data

    def resolve(base,href):
        url=urlsplit(href)
        if url.scheme or url.netloc:
            raise ValueError("EPUB 只支持书内资源。")
        result=posixpath.normpath(posixpath.join(posixpath.dirname(base),unquote(url.path)))
        if result.startswith(("/","../")) or "\\" in result:
            raise ValueError("EPUB 内部路径无效。")
        return result

    def read(name,limit=8*1024**2):
        nonlocal remaining
        entry=z.getinfo(name)
        if entry.file_size>min(limit,remaining) or entry.flag_bits&1:
            raise ValueError("EPUB 资源过大或受到加密保护。")
        remaining -= entry.file_size
        return z.read(entry)

    def xml(name):
        data=read(name,2*1024**2)
        if b"<!entity" in data.replace(b"\0",b"").lower():
            raise ValueError("EPUB 包含不支持的 XML 实体。")
        return ET.fromstring(data)

    folder.mkdir(parents=True,exist_ok=True)
    target=folder/(key(path,signature,"epub")+".txt")
    if target.is_file() and target.stat().st_size:
        touch(target)
        return target
    remaining=160*1024**2
    temp=None
    try:
        with ZipFile(path) as z, tempfile.NamedTemporaryFile("wb",dir=folder,delete=False) as output:
            temp=Path(output.name)
            container=xml("META-INF/container.xml")
            opf=container.find(".//{*}rootfile").attrib["full-path"]
            package=xml(opf)
            items={x.get("id"):x for x in package.findall(".//{*}manifest/{*}item")}
            toc={}
            for entry in items.values():
                nav="nav" in entry.get("properties","").split()
                if not nav and entry.get("media-type")!="application/x-dtbncx+xml":
                    continue
                location=resolve(opf,entry.get("href",""))
                try:
                    tree=xml(location)
                    for item in tree.iter():
                        if nav and item.tag.endswith("}a") and item.get("href"):
                            uri,label=item.get("href"),"".join(item.itertext())
                        elif not nav and item.tag.endswith("navPoint"):
                            node=item.find("{*}content")
                            if node is None:
                                continue
                            uri,label=node.get("src",""),item.findtext("{*}navLabel/{*}text","")
                        else:
                            continue
                        if uri and not urlsplit(uri).scheme and label.strip():
                            toc.setdefault(resolve(location,uri),label.strip())
                except (ET.ParseError,KeyError):
                    continue
            count=0
            for ref in package.findall(".//{*}spine/{*}itemref"):
                item=items.get(ref.get("idref"))
                if item is None or ref.get("linear")=="no" or "nav" in item.get("properties","").split():
                    continue
                if item.get("media-type") not in ("application/xhtml+xml","text/html","application/xml"):
                    continue
                name=resolve(opf,item.attrib["href"])
                raw=read(name)
                if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
                    html=raw.decode("utf-16")
                else:
                    try:
                        html=raw.decode("utf-8-sig")
                    except UnicodeError:
                        html=raw.decode("gb18030")
                parser=Text()
                parser.feed(html)
                parser.close()
                lines=[line.strip() for line in "".join(parser.parts).splitlines() if line.strip()]
                if not lines:
                    continue
                count+=1
                if heading_number(lines[0]) is None:
                    title=" ".join((parser.heading or toc.get(name,"")).split())[:90]
                    # An ordinal in prose or a section title (第二节课) is not a chapter.
                    # Keep real EPUB navigation titles such as 晨光 for unnumbered books.
                    if heading_number(title) is not None:
                        lines.insert(0,title)
                    elif (title and not ORDINAL.match(title) and not ORDINAL.match(lines[0])
                          and not any(heading_number(line) is not None for line in lines)):
                        if title==lines[0]:
                            lines.pop(0)
                        lines.insert(0,f"第{count}章 {title}")
                output.write(("\n".join(lines)+"\n\n").encode("utf8"))
            if not count:
                raise ValueError("未找到可阅读的正文。暂不支持纯图片或加密 EPUB。")
        os.replace(temp,target)
        return target
    except (BadZipFile,KeyError,AttributeError,RuntimeError,ET.ParseError,UnicodeError,zlib.error,NotImplementedError) as e:
        raise ValueError("EPUB 结构或编码不受支持，请使用未加密的文字版 EPUB。") from e
    finally:
        if temp:
            temp.unlink(missing_ok=True)
