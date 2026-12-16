import hashlib
import json
import threading
import time
from unittest.mock import Mock
from zipfile import ZipFile
import pytest
import book_cache, chapters, desktop_ui, reader, reading_tools


@pytest.mark.parametrize("title,n",[
    ("一四五",145),("一百四十五",145),("145",145),("１４５",145),("〇一四五",145),
    ("十",10),("十一",11),("二十",20),("一百零七",107),("一千零一十",1010),
    ("两千零六十二",2062),("二〇六二",2062),("二零零七",2007),("零",0),
    ("一万零三",10003),("十二万三千四百五十六",123456)])
def test_number(title,n):
    for s in (title,"第"+title+"章","第 "+title+" 章"):
        assert chapters.requested_number(s)==n
    assert chapters.heading_number(" 【第 "+title+" 章】 旅程")==n

@pytest.mark.parametrize("line",[
    "第二节课","第二节课开始了","第2节","第三回","第十课","第一四五页",
    "第一百四十五节课 本章重点","第十十章","第百章","第一百千章",
    "他读到第一四五章。","第123456789章","第2 节 第145章"])
def test_ignore_prose_and_malformed_titles(line):
    assert chapters.heading_number(line) is None
    assert chapters.requested_number(line) is None

@pytest.mark.parametrize("encoding",["utf-8-sig","utf-16","gb18030"])
def test_aliases_keep_original_offsets_and_remove_only_real_duplicates(tmp_path,encoding):
    p=tmp_path/"book.txt"
    p.write_text("第二节课开始了\n"+"中"*8200+"第八章\n第一四五章 春\n第二节课\n原文\n第一百四十五章 春\n第二节课\n原文\n第146章 夏\n继续\n",encoding=encoding)
    stop=threading.Event()
    items=chapters.scan(p,encoding,stop)
    assert [i.number for i in items]==[145,145,146]
    assert reading_tools.duplicates(p,encoding,items,stop)==((items[1].offset,items[2].offset),)
    with p.open(encoding=encoding) as f:
        for item in items:
            f.seek(item.offset)
            assert f.readline().strip()==item.title
    lines,_=reader.read_lines(p,encoding,items[0].offset,32,4,reading_tools.Layout(smart=True))
    assert lines[:2]==["第一四五章 春","　　第二节课"]

def test_stale_chapter_cache(tmp_path):
    p=tmp_path/"test.txt"
    p.write_text("第一百四十五章\n正文",encoding="utf8")
    sig=(1,2)
    key=hashlib.sha256(json.dumps([str(p),list(sig),"utf8",2]).encode()).hexdigest()
    (tmp_path/(key+".json")).write_text("[]")
    assert book_cache.chapter_index(tmp_path,p,p,"utf8",sig,threading.Event(),chapters.scan)[0].number==145

def test_epub_does_not_invent_chapters_for_lessons(tmp_path):
    p=tmp_path/"example.epub"
    parts=["<h1>第一四五章 开端</h1><p>第二节课</p>","<h1>第二节课</h1><p>读书。</p>",
           "<p>第三节课开始了。</p>","<h2>第一百四十六章 夏</h2><p>结束</p>"]
    with ZipFile(p,"w") as z:
        z.writestr("META-INF/container.xml",'<container><rootfile full-path="a.opf"/></container>')
        manifest=spine=""
        for i,part in enumerate(parts):
            manifest+=f'<item id="s{i}" href="s{i}.xhtml" media-type="application/xhtml+xml"/>'
            spine+=f'<itemref idref="s{i}"/>'
            z.writestr(f"s{i}.xhtml",part)
        z.writestr("a.opf",f"<package><manifest>{manifest}</manifest><spine>{spine}</spine></package>")
    target=book_cache.epub(tmp_path,p,(1,2))
    assert [c.number for c in chapters.scan(target,"utf8",threading.Event())]==[145,146]
    assert target.read_text("utf8").count("第二节课")==2

def test_inline_and_tray_jump_by_alias(tmp_path,monkeypatch):
    import gc
    try:
        _check_windows(tmp_path,monkeypatch)
    finally:
        # Release Tk objects before another test creates a Tcl interpreter.
        gc.collect()


def _check_windows(tmp_path,monkeypatch):
    monkeypatch.setattr(reader,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(reader,"BOOK_CACHE",tmp_path/"cache")
    monkeypatch.setattr(reader,"DesktopControls",Mock())
    monkeypatch.setattr(reader,"catalog",lambda directory:{})
    root=reader.tk.Tk()
    root.withdraw()
    a=reader.Reader(root)
    a.queue_frame=Mock()
    p=tmp_path/"example.txt"
    p.write_text("第一四五章 海\n第二节课\n第一百四十六章 山\n正文\n第147章 林\n结束",encoding="utf8")
    try:
        a.open_book(p)
        limit=time.monotonic()+3
        while a.chapter_loading and time.monotonic()<limit:
            root.update()
            time.sleep(.01)
        assert list(a.chapter_by_number)==[145,146,147]
        assert desktop_ui.filtered(list(a.chapter_by_title),"145")==["第一四五章 海"]
        box=a.ui.chapter
        for query,heading in (("一百四十五","第一四五章 海"),("146","第一百四十六章 山"),("第一四七章","第147章 林")):
            box.query.set(query)
            box.search()
            assert box.matches==[heading]
            box.submit()
            assert a.lines[0]==heading
        a.open_chapter()
        a.tray_search.query.set("第二节课")
        assert a.tray_search.matches==[]
        a.tray_search.query.set("第145章")
        assert a.tray_search.matches==["第一四五章 海"]
        a.tray_search.submit()
        assert a.lines[0]=="第一四五章 海"
    finally:
        a.close()
