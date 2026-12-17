import io
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
import edge_mouse as edge
import pointer_panel as panel
import theme_layout as layout
import theme_editor as editor
from vendor_theme import Theme, Layer, PORTRAIT, LANDSCAPE
import reader


@pytest.mark.parametrize("side,pos",list(zip(edge.EDGES[1:],[(730,1079),(830,0),(0,340),(1919,700)])))
def test_edge_geometry(side,pos):
    assert edge.boundary(side,*pos,1920,1080)
    assert not edge.boundary(side,0,0,1920,1080)
    rect,point = edge.area(side,*pos,1920,1080)
    x,y,w,h = rect
    assert edge.coords(rect,*point)
    assert edge.coords(rect,x-1,y) is None
    assert edge.coords(rect,x+w,y+h) is None
    assert edge.coords(rect,x+w//2,y+h//2)==(960,240)


@pytest.mark.parametrize("flip",[True,False])
@pytest.mark.parametrize("side",["左侧","右侧"])
def test_panel_cursor_and_book(flip,side):
    p = panel.Panel()
    f = reader.ScreenOutput((("示例",),32,"黑色",side),False,flip,0,("pointer",None),False)
    for x,y in ((237,200),(530,311),(1919,479),(0,0)):
        data = p.encode(replace(f,pointer=(x,y,"reading",78)),reader.reading_page)
        assert len(data)<=524288
        with Image.open(io.BytesIO(data)) as im:
            seen=reader.wire_image(im,not flip)
            assert seen.size==layout.SIZE
            assert seen.getpixel((100 if side=="左侧" else 1470,450))[:3]==(16,16,16)
            assert seen.getpixel((x,y))!=p.base.getpixel((x,y))
    for key,_,(x,y,r,b) in panel.buttons("reading",side):
        assert panel.hit("reading",side,(x+r)//2,(y+b)//2)==key
    assert panel.hit("reading",side,300 if side=="左侧" else 1530,400)=="next"


def test_mouse_from_tray_no_real_cursor(tmp_path,monkeypatch):
    monkeypatch.setattr(reader,"APP_DIR",tmp_path)
    monkeypatch.setattr(reader,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(reader,"DesktopControls",Mock())
    monkeypatch.setattr(reader.Reader,"queue_frame",Mock())
    monkeypatch.setattr(reader.Reader,"schedule_status",Mock())
    monkeypatch.setattr(reader.Reader,"start_hotkeys",Mock())
    u=Mock()
    u.GetSystemMetrics.side_effect=lambda n: (1920,1080)[n]
    u.GetAsyncKeyState.return_value=0
    u.MonitorFromPoint.return_value=0
    monkeypatch.setattr(edge,"user",u)
    monkeypatch.setattr(edge,"cursor",lambda:(720,1079))
    monkeypatch.setattr(edge.tk.Toplevel,"focus_force",lambda win:None)
    root=reader.TrayRoot()
    a=reader.Reader(root)
    try:
        assert a.edge_mouse is None
        a.desktop.session_locked=False
        a.select_screen_mode(True)
        a.connection_changed("online")
        a.configure_edge("下边缘")
        m=a.edge_mouse
        m.cooldown=0
        m.tick()
        assert not m.win
        m.since-=1
        m.tick()
        assert m.win and a.frame.pointer and a._ui is None
        m.scroll(SimpleNamespace(delta=-120))
        assert a.brightness()==95
        m.click(SimpleNamespace(x_root=725,y_root=775))
        assert a.screen_mode=="music" and m.win is None and a.frame.pointer is None
        a.configure_edge(edge.OFF)
        assert not a.edge_mouse and not m.job
    finally:
        a.close()


def test_independent_layouts_and_invalid_data(tmp_path):
    layout.save(tmp_path,layout.BUILTIN,{"1904,44":(8,-2,False),"bad":(2000,0,False)})
    assert layout.load(tmp_path,layout.BUILTIN)=={"1904,44":(8,-2,False)}
    assert not layout.load(tmp_path,"elsewhere")
    layout.path_for(tmp_path,layout.BUILTIN).write_text("{")
    assert layout.load(tmp_path,layout.BUILTIN)=={}


def test_return_to_standalone_stream(monkeypatch):
    import sd_theme
    from fullscreen_theme import Playback
    reader_app = reader.Reader.__new__(reader.Reader)
    reader_app.player = sd_theme.Player()
    reader_app.player.stream = Mock(spec=sd_theme.PacedStream)
    reader_app.video = reader_app.sensors = None
    reader_app.full_player = Mock()
    reader_app.full_player.present.return_value = Playback("test")
    reader_app.full_player.key = (("loop",None),True)
    send = Mock()
    monkeypatch.setattr(sd_theme,"display_image",send)
    frame = reader.ScreenOutput(((),32,"白色","右侧"),True,True,0,("pointer",None),False,
                                pointer=(320,180,"fullscreen",95))
    reader_app.send_current_frame(frame)
    reader_app.send_current_frame(frame)
    send.assert_called_once()
    reader_app.send_current_frame(replace(frame,source=("loop",None),pointer=None))
    assert reader_app.pointer_panel is None
    assert reader_app.player.overlay_key is not None
    reader_app.player.stream.close.assert_not_called()


@pytest.mark.parametrize("size",[LANDSCAPE,PORTRAIT])
def test_vendor_upright_shift(size):
    t=Theme.__new__(Theme)
    t.size,t.foreground_start,t.signature=size,1,"sample"
    t.layers=[Layer("Image",(100,180),{},Image.new("RGBA",(12,16),"white"),"1")]
    before=t.landscape(t.decoration()).getbbox()
    t.apply_layout({"1":(8,-2,False)})
    after=t.landscape(t.decoration()).getbbox()
    assert tuple(b-a for a,b in zip(before,after))==(8,-2,8,-2)
    assert t.signature!="sample"


def test_vendor_short_fields(monkeypatch):
    import vendor_theme as vendor
    assert len(vendor.calendar_value("DATE","Y"))==4
    assert len(vendor.calendar_value("DATE","D"))==2
    assert len(vendor.calendar_value("DATE","M_en"))==3
    draw=Mock()
    monkeypatch.setattr(vendor,"draw_text",draw)
    layer=Layer("Data",(0,0),{"<m_data>k__BackingField":{
        "<DataName>k__BackingField":"TIME","<SubName>k__BackingField":"h:m"}})
    t=Theme.__new__(Theme)
    t.font_directory=None
    t.draw_layer(None,None,layer,{"TIME":("16:03:51","",1)},1)
    assert draw.call_args.args[-1]=="16:03"


def test_builtin_shift_only_target_and_cache(tmp_path):
    from fullscreen_theme import FullscreenTheme
    player=Mock()
    player.present.return_value=("test",1000)
    full=FullscreenTheme(tmp_path,player,None,None)
    key=("builtin",None)
    full.present(key,True,editor.EXAMPLE,0)
    first=full.image(editor.EXAMPLE,None,overlay=True)
    layout.save(tmp_path,layout.BUILTIN,{"1904,44":(8,0,False)})
    full.revision+=1
    full.present(key,True,editor.EXAMPLE,0)
    after=full.image(editor.EXAMPLE,None,overlay=True)
    assert player.overlay_key is None
    assert first.crop((1800,20,1912,80)).tobytes()==after.crop((1808,20,1920,80)).tobytes()
    assert first.crop((0,80,1920,480)).tobytes()==after.crop((0,80,1920,480)).tobytes()
    assert first.tobytes()!=after.tobytes()


def test_editor_transactions(tmp_path):
    import tkinter as tk
    root=tk.Tk()
    root.geometry("940x640+6100+30")
    app=SimpleNamespace(root=root,full_player=SimpleNamespace(directory=tmp_path,revision=0),
                        full_theme=Mock(get=lambda:"测试"),compose=Mock())
    try:
        root.update()
        sprites=[("a","测试",(400,80,440,120),Image.new("RGBA",(40,40),"red"))]
        ed=editor.Editor(app,"demo",Image.new("RGB",layout.SIZE),sprites)
        root.update()
        ed.press(SimpleNamespace(x=round(420*ed.scale),y=round(100*ed.scale)))
        ed.motion(SimpleNamespace(x=round(420*ed.scale)+12,y=round(100*ed.scale)))
        assert ed.edits["a"][0]==round(12/ed.scale)
        ed.undo()
        assert ed.edits=={}
        ed.nudge(1,0,8)
        ed.visibility()
        ed.reset()
        ed.undo()
        ed.save()
        assert layout.load(tmp_path,"demo")=={"a":(8,0,True)}
        assert app.full_player.revision==1
        app.compose.assert_called_once()
    finally:
        root.destroy()
