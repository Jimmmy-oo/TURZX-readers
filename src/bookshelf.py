"""Local bookshelf with small, lazily loaded cover thumbnails."""
from pathlib import Path
from functools import lru_cache
from io import BytesIO
from PIL import Image, ImageOps

def shelves(state):
    recent=state.get("_shelf")
    paths=[s for s in recent if isinstance(s,str)] if isinstance(recent,list) else []
    last=state.get("_last_book")
    if isinstance(last,str):
        paths.insert(0,last)
    paths.extend(k for k in reversed(state) if not k.startswith("_"))
    return list(dict.fromkeys(p for p in paths if Path(p).suffix.lower() in (".txt",".epub")))

def drop_candidates(files):
    """Only inspect headers on import. Extract EPUB text when the book is opened."""
    from zipfile import ZipFile, BadZipFile
    accepted={}
    for raw in files:
        path=Path(raw)
        try:
            if path.suffix.lower() not in (".txt",".epub"):
                continue
            path=path.resolve(strict=True)
            suffix=path.suffix.lower()
            if path in accepted or not path.is_file() or suffix not in (".txt",".epub"):
                continue
            if suffix==".epub":
                with ZipFile(path) as archive:
                    if not archive.getinfo("META-INF/container.xml").file_size:
                        continue
            else:
                with path.open("rb") as source:
                    if not source.read(1):
                        continue
            accepted[path]=None
        except (OSError,ValueError,RuntimeError,KeyError,BadZipFile,NotImplementedError):
            continue
    return list(accepted)

def library_copy(cache,source):
    """Keep imported originals below the non-recursive, disposable cache."""
    import hashlib
    import os
    import tempfile
    source=Path(source).resolve(strict=True)
    info=source.stat()
    if source.suffix.lower() not in (".txt",".epub") or not source.is_file() or not info.st_size:
        raise ValueError("请选择非空的 TXT 或 EPUB 文件。")
    library=cache/"Library"
    library.mkdir(parents=True,exist_ok=True)
    if library.resolve()!=library.absolute():
        raise ValueError("书库目录不能指向其他位置。")
    with source.open("rb") as src:
        digest=hashlib.file_digest(src,"sha256").hexdigest()
        folder=library/digest[:20]
        folder.mkdir(exist_ok=True)
        target=folder/source.name
        if folder.resolve()!=folder or target.is_symlink():
            raise ValueError("书库路径异常，请检查书库目录。")
        if target.exists():
            with target.open("rb") as existing:
                if hashlib.file_digest(existing,"sha256").hexdigest()!=digest:
                    raise ValueError("书库副本已被修改，未覆盖原有文件。")
            return target.resolve()
        src.seek(0)
        temp=None
        try:
            with tempfile.NamedTemporaryFile(dir=folder,delete=False) as out:
                temp=Path(out.name)
                check=hashlib.sha256()
                while chunk:=src.read(512*1024):
                    check.update(chunk)
                    out.write(chunk)
            if check.hexdigest()!=digest or source.stat().st_mtime_ns!=info.st_mtime_ns:
                raise ValueError("正在导入的文件已改变，请重试。")
            os.utime(temp,ns=(info.st_atime_ns,info.st_mtime_ns))
            temp.rename(target)  # Windows rejects an existing destination.
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    return target


def import_copies(cache,files):
    copies={}
    for path in drop_candidates(files):
        copies[library_copy(cache,path)]=None
    return list(copies)


def remember(state,path):
    state["_shelf"]=list(dict.fromkeys([str(path),*shelves(state)]))
    state["_last_book"]=str(path)

def revised(state,old,new=None,record=None):
    """Stage a shelf edit without modifying live reading state or book files."""
    paths=shelves(state)
    key=str(old)
    if key not in paths:
        raise ValueError("书架已变化，请重新选择。")
    modes=state.get("_chapter_modes")
    modes=dict(modes) if isinstance(modes,dict) else {}
    if new is not None:
        if new.suffix.lower()!=old.suffix.lower():
            raise ValueError("请选取与原书相同格式的文件。")
        if any(Path(p)==new and p!=key for p in (*paths,*modes)):
            raise ValueError("所选文件已有书架记录，未覆盖其进度。请重新选择。")
    result=state.copy()
    result.pop(key,None)
    mode=modes.pop(key,None)
    if new is not None:
        result[str(new)]=record
        if mode is not None:
            modes[str(new)]=mode
    if "_chapter_modes" in state:
        result["_chapter_modes"]=modes
    result["_shelf"]=[str(new) if p==key else p for p in paths if p!=key or new is not None]
    if result.get("_last_book")==key:
        if new is None:
            result.pop("_last_book")
        else:
            result["_last_book"]=str(new)
    return result


def remap_history(record,text_path,encoding,total):
    """Project old offsets onto valid character boundaries of a revised edition."""
    import codecs
    old_total=record.get("text_bytes")
    signature=record.get("signature")
    if not old_total and isinstance(signature,list) and signature:
        old_total=signature[0]
    if type(old_total) is not int or old_total<=0:
        old_total=total
    history={key:record[key] for key in ("history","line_history")
             if isinstance(record.get(key),list) and all(type(i) is int and i>=0 for i in record[key])}
    positions={value for values in history.values() for value in values}
    # A text seek cookie's low word is the decoder restart byte. Never scale its flags.
    decoder=codecs.getincrementaldecoder(encoding)()
    mapped={}
    with text_path.open("rb") as source:
        for value in sorted(positions,key=lambda n:n&((1<<64)-1)):
            target=min(total-1,(value&((1<<64)-1))*total//old_total)
            while source.tell()<target:
                chunk=source.read(min(65536,target-source.tell()))
                if not chunk:
                    raise ValueError("文件已变化，请重新选择。")
                decoder.decode(chunk)
            mapped[value]=target-len(decoder.getstate()[0])
    for key,values in history.items():
        record[key]=[mapped[n] for n in values]


def epub_picture(path):
    from zipfile import ZipFile
    from xml.etree import ElementTree as ET
    from urllib.parse import unquote
    import posixpath
    with ZipFile(path) as z:
        def xml(name):
            if z.getinfo(name).file_size>2**21:
                raise ValueError()
            raw=z.read(name)
            if b"<!entity" in raw.replace(b"\0",b"").lower():
                raise ValueError()
            return ET.fromstring(raw)
        package=xml("META-INF/container.xml").find(".//{*}rootfile").get("full-path")
        doc=xml(package)
        ident=next((e.get("content") for e in doc.findall(".//{*}meta") if e.get("name")=="cover"),None)
        covers=[]
        for e in doc.findall(".//{*}manifest/{*}item"):
            if e.get("media-type","") not in ("image/jpeg","image/png","image/webp"):
                continue
            href=unquote(e.get("href",""))
            if "cover-image" in e.get("properties","").split() or ident and ident==e.get("id"):
                covers.insert(0,href)
            elif "cover" in href.lower():
                covers.append(href)
        for href in covers:
            name=posixpath.normpath(posixpath.join(posixpath.dirname(package),href))
            if not name.startswith(("/","../")) and z.getinfo(name).file_size<=6*1024**2:
                return BytesIO(z.read(name))

@lru_cache(maxsize=9)
def thumbnail(path,stamp):
    # Cover errors must not prevent opening a book.
    try:
        src=next((path.with_suffix(e) for e in (".jpg",".png",".jpeg",".webp")
                  if path.with_suffix(e).is_file() and path.with_suffix(e).stat().st_size<=6*1024**2),None)
        if src is None and path.suffix.lower()==".epub":
            src=epub_picture(path)
        if src:
            with Image.open(src,formats=("JPEG","PNG","WEBP")) as picture:
                if picture.width*picture.height<=12000000:
                    picture.draft("RGB",(160,224))
                    return ImageOps.fit(picture.convert("RGB"),(144,196),method=Image.Resampling.LANCZOS)
    except Exception:
        return None

def progress(state,path,stat):
    record=state.get(str(path),{})
    if not isinstance(record,dict) or (stat and record.get("signature")!=[stat.st_size,stat.st_mtime_ns]):
        return None
    if record.get("finished"):
        return 1.
    history=record.get("line_history") or record.get("history")
    total=record.get("text_bytes",stat.st_size if stat and path.suffix.lower()==".txt" else 0)
    if isinstance(total,int) and total>0 and isinstance(history,list) and history and isinstance(history[-1],int):
        return min(1,(history[-1]&((1<<64)-1))/total)
