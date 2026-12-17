import io
import json
import threading
from zipfile import ZipFile
from pathlib import Path
from unittest.mock import Mock
import pytest
from PIL import Image
import reader as r
import chapters
import bookshelf
import reading_tools as rt
from overlay_layers import Layers
from telemetry import Readings
import desktop_controls as dc
import desktop_ui as ui

@pytest.fixture
def app(tmp_path,monkeypatch):
    monkeypatch.setattr(r,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(r,"BOOK_CACHE",tmp_path/"books")
    monkeypatch.setattr(r,"DesktopControls",Mock())
    monkeypatch.setattr(r,"catalog",lambda directory:{})
    root=r.tk.Tk()
    root.withdraw()
    a=r.Reader(root)
    a.queue_frame=Mock()
    a.alerts.set(False)
    a.desktop.session_locked=False
    yield a
    a.close()

@pytest.mark.parametrize("encoding",["utf-8-sig","gb18030","utf-16"])
def test_reflow_keeps_source_offsets(tmp_path,encoding):
    book=tmp_path/"input.txt"
    body=("山风轻轻拂过，远处是连绵的群山。"*8+"https://abc.com/test?q=44"+"天空。" *15)
    original="第1章 旅途\n\n  "+body+"\n请记住本站网址 xxx\n第2章 下一段\n"+"    东风吹，梨花开。\n"*30
    book.write_text(original,encoding=encoding)
    before=book.read_bytes()
    style=rt.Layout(clean=True,smart=True,spacing=3)
    lines,offsets=r.read_lines(book,encoding,0,32,42,style)
    assert lines[0]=="第1章 旅途" and lines[1].startswith("　　山风")
    assert "https" not in "".join(lines) and "本站" not in "".join(lines)
    assert len(lines)==42 and len(set(offsets))==42
    for i,cookie in enumerate(offsets):
        part,idx=r.read_lines(book,encoding,cookie,32,4,style)
        assert part[:42-i]==lines[i:i+4] and idx[:42-i]==offsets[i:i+4]
    assert book.read_bytes()==before

def test_duplicates(tmp_path):
    p=tmp_path/"s.txt"
    p.write_text("第1章 正文\n首段\n第2章 明天\n次段\n第2章 明天\n次段\n第2章 新卷\n新的内容\n第3章 结束\n再见\n",encoding="utf8")
    stop=threading.Event()
    entries=chapters.scan(p,"utf8",stop)
    skips=rt.duplicates(p,"utf8",entries,stop)
    assert skips==((entries[2].offset,entries[3].offset),)
    lines,_=r.read_lines(p,"utf8",0,32,30,rt.Layout(clean=True),skips)
    assert lines.count("次段")==1 and lines.count("新的内容")==1
    assert r.read_lines(p,"utf8",0,32,30)[0].count("次段")==2

@pytest.mark.parametrize("side",["左侧","右侧"])
@pytest.mark.parametrize("flip",[False,True])
def test_fixed_overlay(side,flip):
    width=r.PANE
    assert width==640
    style=rt.Layout(spacing=1,bold=True,smart=True)
    page=(("　　风吹过山岗，白云舒展。","第二行"),32,"护眼绿",side)
    book=(*page,style,.5)
    metrics=Readings(67,55,12,24,26,113,1,4,"RTX 2050")
    cap=("测试歌词","下一句",1.6)
    def fail():
        raise AssertionError()
    layer=Layers()
    data=layer.encode(metrics,flip,cap,"",fail,book,r.reading_page)
    img=r.render(*page,metrics,None,lyrics=cap,style=style,progress=.5,overlay=True)
    assert Image.open(io.BytesIO(data)).tobytes()==r.wire_image(img,flip).tobytes()
    origin=0 if side=="左侧" else 1920-width
    assert img.getpixel((origin+4,477))!=img.getpixel((origin+width-4,477))
    assert img.getpixel((origin+width-1,450))[3]==255
    assert img.getpixel((origin+width if not origin else origin-1,450))[3]==0

def test_bar_limits():
    assert rt.chapter_fraction(0,(),30,False) is None
    assert rt.chapter_fraction(36,(12,60),90,False)==.5
    assert rt.chapter_fraction(60,(12,60),90,False)==0
    assert rt.chapter_fraction(80,(12,60),90,True)==1
    assert rt.Layout.load({"spacing":123,"family":[]})==rt.DEFAULT

def test_shelf_and_style(app,tmp_path):
    a=app
    p,q=[tmp_path/(n+".txt") for n in "AB"]
    for path in (p,q):
        path.write_text("第1章 山海\n"+"他的脚步落在雪上。\n"*240,encoding="utf8")
    a.open_book(p)
    a.next()
    saved=a.history[-1]
    a.open_book(q)
    a.change_layout(smart=True,family="楷体",bold=True,clean=True)
    a.ui.open_shelf_book(p)
    assert a.history[-1]==saved and a.style.smart
    assert bookshelf.shelves(a.state)==[str(p),str(q)]
    assert 0<bookshelf.progress(a.state,p,p.stat())<1
    data=json.loads(r.STATE.read_text("utf8"))
    assert rt.Layout.load(data["_preferences"]["layout"])==a.style
    for name in ("shelf","typography","settings"):
        a.ui.open_panel(name)
        a.ui.p=ui.Painter()
        a.ui.targets=[]
        a.ui.management()
        assert a.ui.targets
    a.progress_mode.set("隐藏")
    a.settings_changed()
    assert a.frame.progress is None

def test_embedded_cover(tmp_path):
    path=tmp_path/"book.epub"
    out=io.BytesIO()
    Image.new("RGB",(200,300),"red").save(out,format="PNG")
    with ZipFile(path,"w") as z:
        z.writestr("META-INF/container.xml",'<c><rootfile full-path="OPS/book.opf"/></c>')
        z.writestr("OPS/book.opf",'<doc><manifest><item href="x.png" properties="cover-image" media-type="image/png"/></manifest></doc>')
        z.writestr("OPS/x.png",out.getvalue())
    assert bookshelf.thumbnail(path,1).getpixel((20,20))==(255,0,0)

@pytest.mark.parametrize("mode",["fullscreen","reading","music","ai"])
def test_session_switch(app,tmp_path,mode):
    a=app
    p=tmp_path/"demo.txt"
    p.write_text("第1章 你好\n"+"一行文字\n"*50,encoding="utf8")
    a.open_book(p)
    a.next()
    a.tray_mode(mode)
    before=a.history[:],a.frame.source,a.frame.values
    a.session_changed(True)
    assert a.standby and a.screen_mode==mode
    assert a.frame.source==("loop",None) and a.frame.standby and not a.frame.values
    assert not a.frame.lyrics and not a.frame.ai_pair and a.status_job is None
    a.desktop_key(r.hotkeys.NEXT,remote=True)
    a.desktop_key(r.hotkeys.SWITCH)
    a.compose(periodic=True)
    assert a.frame.standby
    a.session_changed(False)
    assert a.screen_mode==mode and not a.standby and not a.frame.standby
    assert before==(a.history,a.frame.source,a.frame.values)
    a.lock_animation.set(False)
    a.session_changed(True)
    assert not a.standby

def test_dispatch_session():
    d=dc.DesktopControls.__new__(dc.DesktopControls)
    d.on_session=Mock()
    d.session_locked=d.closed=d.refresh_media=False
    d.jx13=None
    d.volume=dc.VolumeMatch()
    d.wake=threading.Event()
    d.events=dc.deque()
    for state in (7,7,8):
        d.window_proc(None,dc.WM_WTSSESSION_CHANGE,state,1)
        d.dispatch()
    assert [c.args[0] for c in d.on_session.call_args_list]==[True,False]



def test_progress_control(app,tmp_path,monkeypatch):
    a=app
    book=tmp_path/"sample.txt"
    book.write_text("风吹过海岸。\n"*200,encoding="utf-8")
    a.open_book(book)
    a.next()
    a.bounds=(0,a.total_bytes//2)
    a.update_progress()
    a.compose()
    assert a.progress_mode.get()=="章节"
    whole=a.history[-1]/a.total_bytes
    assert a.frame.progress==pytest.approx(whole*2)
    history=list(a.history)
    a.ui.open_panel("typography")
    a.ui.p=ui.Painter()
    a.ui.targets=[]
    a.ui.typography()
    def tap(x):
        targets=[f for l,y,w,h,f in a.ui.targets if l<=x<=l+w and y<=576<=y+h]
        assert len(targets)==1
        targets[0]()
    with monkeypatch.context() as patch:
        patch.setattr(a,"refresh",Mock(side_effect=AssertionError("reflow")))
        tap(690)
        assert a.frame.progress==pytest.approx(whole)
        assert r.load_state()["_preferences"]["progress_mode"]=="整书"
        tap(844)
        assert a.frame.progress is None and r.load_state()["_preferences"]["chapter_bar"] is False
        tap(770)
        assert a.frame.progress==pytest.approx(whole*2)
        assert a.history==history
    a.bounds=()
    tap(690)
    assert a.frame.progress==pytest.approx(whole)
    a.next()
    assert a.frame.progress>whole
    a.select_screen_mode(True)
    assert a.frame.progress is None
    a.select_screen_mode(False)
    assert a.frame.progress>whole
    a.history=[(1<<72)+a.total_bytes//4]
    a.forward_offsets=[1]
    a.update_progress()
    assert a.progress_value==.25
    a.forward_offsets=[]
    a.update_progress()
    assert a.progress_value==1.0


def test_progress_line_pixels():
    from PIL import ImageChops
    for color in r.PALETTES:
        page=r.reading_page(("海岸",),32,color)
        base=r.reading_page(("海岸",),32,color,progress=0.)
        assert ImageChops.difference(base,page).getbbox()==(0,476,640,479)
        for pct,width in [(0.0001,1),(.5,320),(.99999,639),(1.,640)]:
            active=r.reading_page(("海岸",),32,color,progress=pct)
            assert ImageChops.difference(base,active).getbbox()==(0,476,width,479)


def test_reading_enhancement_switch(app,tmp_path):
    a=app
    p=tmp_path/"book.txt"
    p.write_text(("清风入夜，江面平静。船头的他问：“还有多远？”\n"*90),encoding="utf8")
    a.open_book(p)
    a.change_layout(spacing=1)
    a.next()
    pos=a.history[-1]
    original=a.style
    lines=list(a.lines)
    assert not original.enhanced
    a.ui.open_panel("typography")
    for enabled in (True,False):
        a.ui.p=ui.Painter()
        a.ui.targets=[]
        a.ui.management()
        a.ui.scale=1
        a.ui.ox=a.ui.oy=0
        index=a.ui.find(type("Point",(),dict(x=863,y=374)))
        assert index>=0
        a.ui.targets[index][-1]()
        assert a.style.enhanced is enabled and a.history[-1]==pos
        assert a.style.save()==dict(original.save(),enhanced=enabled)
        assert (a.lines!=lines) is enabled
        saved=json.loads(r.STATE.read_text("utf8"))
        assert rt.Layout.load(saved["_preferences"]["layout"])==a.style
        assert saved[str(p)]["history"][-1]==pos
