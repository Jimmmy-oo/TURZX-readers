import gc
import json
import time
from threading import Event
from unittest.mock import Mock
import pytest
import chapters
import reader
import reading_tools


@pytest.mark.parametrize("title,mode,n",[
    ("Episode 5", "episode",5),("episode005","episode",5),("EPISODE #１２","episode",12),
    ("Episode. 145","episode",145),("Episode：一四五","episode",145),
    ("第5话","hua",5),("第一百四十五话","hua",145),("第 〇五 話","hua",5),
    ("第五章","chapter",5)])
def test_alias(title,mode,n):
    assert chapters.heading(f" 【{title}】 第一夜")==(mode,n)
    assert chapters.requested_number(title)==n
    assert chapters.heading_number(title,mode)==n
    assert all(chapters.heading_number(title,k) is None for k in chapters.LABELS if k!=mode)


@pytest.mark.parametrize("line",["第二节课","第5回","看过 Episode 5","Episodes 3","Episode 5th","Episode 1.5","Episode 123456789","他读到第５话","Episode of rain"])
def test_avoid_prose(line):
    assert chapters.heading(line) is None
    assert chapters.requested_number(line) is None


@pytest.mark.parametrize("encoding",["utf-8-sig","utf-16","gb18030"])
def test_per_book_selection(tmp_path,encoding):
    p=tmp_path/"test.txt"
    p.write_text("第1章 插页\n第二节课\n第1话 星河\nEpisode 5 海\n第2话 奔跑\nEpisode 6 花\nEpisode 7 夜\n",encoding=encoding)
    for mode,nums in [("auto",[5,6,7]),("chapter",[1]),("hua",[1,2]),("episode",[5,6,7])]:
        items=chapters.scan(p,encoding,Event(),mode)
        assert [c.number for c in items]==nums
        assert len({chapters.heading(c.title)[0] for c in items})==1
        with p.open(encoding=encoding) as f:
            for c in items:
                f.seek(c.offset)
                assert f.readline().strip()==c.title


def test_tie_and_duplicates(tmp_path):
    p=tmp_path/"mix.txt"
    p.write_text("第1话 上\nEpisode 3\n第一章 冬\n第2话 下\nEpisode 4\n第二章 春\n",encoding="utf8")
    assert chapters.scan(p,"utf8",Event())[0].title=="第一章 冬"
    p.write_text("第3话 标题\n第1章 插页\n正文\n第3话 标题\n第1章 插页\n正文\n第4话 下\n",encoding="utf8")
    items=chapters.scan(p,"utf8",Event())
    assert [i.number for i in items]==[3,3,4]
    spans=reading_tools.duplicates(p,"utf8",items,Event(),"hua")
    assert spans==((items[1].offset,items[2].offset),)
    lines,_=reader.read_lines(p,"utf8",0,32,8,reading_tools.Layout(smart=True,clean=True),spans,"hua")
    assert lines==["第3话 标题","　　第1章 插页","　　正文","第4话 下"]


def test_per_book_ui(monkeypatch,tmp_path):
    gc.collect()
    try:
        _per_book_ui(monkeypatch,tmp_path)
    finally:
        gc.collect()


def _per_book_ui(monkeypatch,tmp_path):
    monkeypatch.setattr(reader,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(reader,"BOOK_CACHE",tmp_path/"books")
    monkeypatch.setattr(reader,"DesktopControls",Mock())
    monkeypatch.setattr(reader,"catalog",lambda directory:{})
    root=reader.tk.Tk()
    root.withdraw()
    a=reader.Reader(root)
    a.queue_frame=Mock()
    def ready():
        until=time.monotonic()+4
        while a.chapter_loading and time.monotonic()<until:
            root.update()
            time.sleep(.01)
        assert not a.chapter_loading
    def pick(root,title,options,current,callback):
        assert list(options)==list(chapters.RULES.values())
        callback(chapters.RULES["hua"])
    p=tmp_path/"A.txt"
    q=tmp_path/"B.txt"
    p.write_text("第一章 插页\n第5话 星\nEpisode 14 日\nEpisode 15 夜\n第二节课\n"+"雪花落下。\n"*20,encoding="utf8")
    q.write_text("第1话 开始\n第二话 月色\n",encoding="utf8")
    try:
        a.open_book(p)
        ready()
        assert a.chapter_mode=="auto" and a.chapter_rule=="episode"
        assert list(a.chapter_by_number)==[14,15]
        box=a.ui.chapter
        box.query.set("episode 15")
        box.search()
        box.submit()
        assert a.lines[0]=="Episode 15 夜"
        prior=a.history[-1]
        import desktop_ui
        monkeypatch.setattr(desktop_ui,"pick",pick)
        a.ui.chapter_rules()
        ready()
        assert a.history[-1]==prior and list(a.chapter_by_number)==[5]
        assert len(a.bounds)==1
        a.open_chapter()
        a.tray_search.query.set("第五话")
        a.tray_search.submit()
        assert a.lines[0]=="第5话 星"
        a.open_book(q)
        ready()
        assert a.chapter_mode=="auto" and a.chapter_rule=="hua"
        a.set_chapter_mode("episode")
        ready()
        assert not a.bounds and not a.chapter_by_title
        a.state=json.loads(reader.STATE.read_text("utf8"))
        a.open_book(p)
        ready()
        assert a.chapter_mode=="hua" and list(a.chapter_by_number)==[5]
        a.set_chapter_mode("chapter")
        a.set_chapter_mode("episode")
        a.set_chapter_mode("auto")
        ready()
        assert a.chapter_mode=="auto" and a.chapter_rule=="episode"
        assert list(a.chapter_by_number)==[14,15]
        assert json.loads(reader.STATE.read_text("utf8"))["_chapter_modes"]=={str(q):"episode"}
    finally:
        a.close()
