"""Pointer routing and desktop navigation, without real hardware."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from desktop_ui import Desktop, Painter
from edge_mouse import EdgeMouse


def desktop():
    u=Desktop.__new__(Desktop)
    u.app=Mock(screen_mode="reading",path="demo.txt",screen_off=False,standby=False,closing=False)
    u.view=None
    u.pinned=False
    u.app.preview_pinned=False
    u.body_skip=u.scroll_limit=u.scroll_y=0
    u.chapter=Mock(opened=False)
    u.scale,u.ox,u.oy=1.25,25,37
    u.bar=Mock()
    u.foot=Mock()
    u.tip=u.root=Mock()
    u.positions={}
    u.layout={}
    u.layout_mode=u.pin_art=None
    u.poster=None
    u.fast_frame=u.scroll_hover=u.pin_visible=u.preview_active=False
    u.hints={}
    u.content_height=740
    u.scroll_drag=u.board=None
    u.cv=Mock()
    u.cv.winfo_pointerxy.return_value=(-1,-1)
    u.cv.winfo_rootx.return_value=u.cv.winfo_rooty.return_value=0
    u.cv.winfo_width.return_value=1175
    u.cv.winfo_height.return_value=800
    u.targets=[]
    u.invalidate=Mock()
    return u


def wheel(u,x,y):
    xx,yy=u.project(x,y)
    return u.wheel(SimpleNamespace(x=xx,y=yy,delta=-120))


def test_scroll_only_over_preview():
    u=desktop()
    u.app.fullscreen=False
    for x,y in [(-1,160),(940,76),(470,63),(470,299),(490,310),(480,350),(390,470),(300,590)]:
        wheel(u,x,y)
    u.app.wheel.assert_not_called()
    for x in (0,470,939):
        assert wheel(u,x,180)=="break"
    assert u.app.wheel.call_count==3
    u.app.wheel.reset_mock()
    for view in ("typography","settings"):
        u.view=view
        wheel(u,470,180)
    u.view=None
    u.chapter.opened=True
    wheel(u,470,180)
    u.chapter.opened=False
    u.app.screen_off=True
    wheel(u,470,180)
    u.app.screen_off=False
    u.app.screen_mode="music"
    wheel(u,470,180)
    u.app.wheel.assert_not_called()


def test_panel_scroll_checks_current_position_even_before_poll():
    m=EdgeMouse.__new__(EdgeMouse)
    m.ready=lambda:True
    m.win=True
    m.rect=(200,40,800,200)
    m.app=Mock(screen_mode="reading",path="demo.txt")
    for x,y in [(199,90),(250,39),(1000,100),(300,240)]:
        m.scroll(SimpleNamespace(x_root=x,y_root=y,delta=-120))
    m.app.wheel.assert_not_called()
    m.scroll(SimpleNamespace(x_root=430,y_root=166,delta=120))
    m.app.wheel.assert_called_once()


@pytest.mark.parametrize("view",["shelf","settings","library","movies","typography",None])
def test_brand_returns_to_active_mode(view):
    u=desktop()
    u.view=view
    u.p=Painter()
    u.toolbar()
    for x in (50,126):
        u.view=view
        u.scroll_y=80
        px,py=u.project(x,18)
        index=u.find(SimpleNamespace(x=px,y=py))
        assert index>=0
        u.targets[index][-1]()
        assert u.view is None and u.scroll_y==0 and u.app.screen_mode=="reading"
    u.app.tray_mode.assert_not_called()


def test_continuous_scroll_and_resize():
    u=desktop()
    w,h=u.viewport(940,740)
    assert h>740 and u.scroll_limit==h-740
    wheel(u,470,510)
    first=u.scroll_y
    assert 0<first<u.scroll_limit and u.oy==-first
    wheel(u,470,520)
    assert u.scroll_y==u.scroll_limit
    u.scroll_to(0)
    for delta in (-30,-30,-30,-30):
        u.wheel(SimpleNamespace(x=350,y=498,delta=delta))
    assert abs(u.scroll_y-first)<=2
    u.viewport(940,1200)
    assert u.scroll_limit==0 and u.scroll_y==0 and u.oy==0
    wheel(u,470,510)
    assert u.scroll_y==0
    u.app.wheel.assert_not_called()


@pytest.mark.parametrize("mode",["fullscreen","ai"])
def test_short_controls_fit_without_scroll(mode):
    u=desktop()
    u.app.screen_mode=mode
    w,h=u.viewport(940,740)
    assert h<=740 and u.scroll_limit==0
    wheel(u,470,515)
    assert not u.invalidate.called and not u.app.wheel.called
    u.viewport(1280,650)
    assert u.scroll_limit>0
    u.viewport(940,800)
    assert u.scroll_limit==0


@pytest.mark.parametrize("mode",["reading","music","fullscreen","ai"])
def test_height_does_not_shrink_preview(mode):
    u=desktop()
    u.app.screen_mode=mode
    for width,height in [(970,600),(1280,750),(960,1130)]:
        w,h=u.viewport(width,height)
        assert w==width and u.ox==0 and u.oy==0
        assert u.project(940,299)[0]==width
        assert u.scroll_limit==max(0,h-height)
        assert h==round(u.content_height*width/940)


def test_toolbar_is_fixed_while_preview_and_modes_scroll():
    u=desktop()
    u.viewport(1175,650)
    u.p=Painter()
    u.toolbar()
    u.modes()
    logo=u.project(53,30)
    settings=u.project(863,32)
    strip=u.project(352,351)
    preview=u.project(100,64)
    for offset in (100,u.scroll_limit,0):
        u.scroll_to(offset)
        assert u.project(53,30)==logo and u.project(863,32)==settings
        assert u.project(100,64)[1]==preview[1]-offset
        assert u.project(352,351)[1]==strip[1]-offset
        event=SimpleNamespace(x=settings[0],y=settings[1],delta=-120)
        i=u.find(event)
        assert i>=0 and u.targets[i][1]<64
        assert u.scrollbar()[0] >= round(64*u.scale)
        u.wheel(event)
        u.app.wheel.assert_not_called()
    u.targets[i][-1]()
    assert u.view=="settings"


def test_body_cannot_take_over_toolbar():
    u=desktop()
    u.viewport(1280,600)
    u.p=Painter()
    u.toolbar()
    u.modes()
    u.scroll_to(430)
    offset=u.scroll_y
    u.reveal(8,55)
    assert u.scroll_y==offset
    u.reveal(390,470)
    assert u.project(0,390)[1]>=round(64*u.scale)
    assert u.project(0,470)[1]<=600
    u.scroll_to(40)
    u.wheel(SimpleNamespace(x=220,y=60,delta=-120))
    u.app.wheel.assert_not_called()
    u.wheel(SimpleNamespace(x=220,y=140,delta=-120))
    u.app.wheel.assert_called_once()


def test_hide_preview_reclaims_height_without_novel_scroll():
    u=desktop()
    u.app.preview_visible=True
    u.viewport(940,740)
    u.scroll_to(70)
    u.p=Painter()
    u.toolbar()
    index=u.find(SimpleNamespace(x=125,y=44))
    assert index>=0
    u.targets[index][-1]()
    assert u.app.preview_visible is False and not u.scroll_y
    u.app.save_progress.assert_called_once()
    u.viewport(940,740)
    assert u.scroll_limit==0 and u.project(200,351)==(200,116)
    u.wheel(SimpleNamespace(x=400,y=180,delta=-120))
    u.app.wheel.assert_not_called()
    u.p=Painter()
    u.modes()
    assert u.find(SimpleNamespace(x=352,y=116))>=0
    u.set_preview(True)
    u.viewport(940,740)
    assert u.project(200,351)==(200,351) and u.scroll_limit>0
    wheel(u,240,180)
    u.app.wheel.assert_called_once()
    u.app.tray_mode.assert_not_called()


def test_pinning_only_fixes_preview_not_mode_buttons():
    u=desktop()
    u.app.preview_visible=True
    u.toggle_pin()
    u.viewport(940,600)
    assert u.pinned
    u.scroll_to(160)
    assert u.project(50,32)==(50,32)
    assert u.project(100,64)==(100,64)
    assert u.project(630,312)==(630,312)
    assert u.project(350,351)==(350,191)
    u.wheel(SimpleNamespace(x=450,y=174,widget=u.bar,delta=-120))
    u.app.wheel.assert_called_once()
    u.set_preview(False)
    u.viewport(940,600)
    assert not u.pinned and u.app.preview_pinned
    u.set_preview(True)
    u.viewport(940,600)
    assert u.pinned
    u.toggle_pin()
    u.viewport(940,600)
    assert not u.pinned and u.scroll_y==0

@pytest.mark.parametrize("mode",["fullscreen","reading","music","ai"])
def test_footer_tracks_bottom_and_excludes_scroll(mode):
    u=desktop()
    u.app.screen_mode=mode
    for h in (600,740,1100):
        u.cv.winfo_height.return_value=h
        u.viewport(940,h)
        for offset in (0,u.scroll_limit):
            u.scroll_to(offset)
            assert u.project(616,u.footer_y)==(616,h-28)
            event=SimpleNamespace(x=672,y=28,widget=u.foot,delta=-120)
            assert u.logical_point(event)==(672,u.footer_y)
            u.press(event)
            u.light_release(event)
            u.app.change_light.assert_called_with(50)
            u.reveal(u.footer_y-21,u.footer_y+21)
            assert u.scroll_y==offset
            top,thumb,_=u.scrollbar()
            assert top+thumb<=h-56
            u.wheel(event)
            u.app.wheel.assert_not_called()
    u.view="settings"
    u.viewport(940,h)
    assert u.body_bottom==h


def test_preview_pin_tracks_image_and_stays_on_top(monkeypatch):
    u=desktop()
    monkeypatch.setattr("desktop_ui.ImageTk.PhotoImage",lambda im:im)
    u.viewport(940,600)
    u.draw_pin()
    normal=u.pin_photo.getpixel((6,15))
    u.cv.create_image.assert_called_once_with(894,71,anchor="nw",image=u.pin_photo,tags="pin",state="hidden")
    assert u.find(SimpleNamespace(x=650,y=312))==-1
    u.press(SimpleNamespace(x=907,y=89,widget=u.cv))
    u.viewport(940,600)
    u.draw_pin()
    assert u.pinned and u.pin_photo.getpixel((6,15))!=normal
    u.scroll_to(150)
    assert u.project(907,89)==(907,89)
    u.board=True
    u.preview()
    u.bar.tag_raise.assert_any_call("pin")

def test_monitor_change_preserves_visible_window():
    from desktop_ui import fit_window
    assert fit_window((3500,70,940,740),(0,0,1920,1040),(760,600),60)==(960,70,940,740)
    assert fit_window((-1500,40,950,700),(-1920,0,0,1040),(760,600),60)==(-1500,40,950,700)
    assert fit_window((0,0,4880,1900),(0,0,1440,900),(760,600),60)==(0,0,1420,840)


def test_independent_scroll_positions_and_resize():
    u=desktop()
    for i,mode in enumerate(("fullscreen","reading","music","ai"),1):
        u.app.screen_mode=mode
        u.viewport(940,600)
        assert u.scroll_y==0
        u.scroll_to(i*20)
    for i,mode in enumerate(("fullscreen","reading","music","ai"),1):
        u.app.screen_mode=mode
        u.viewport(1410,900)
        assert u.scroll_y==30*i
    u.view="settings"
    u.viewport(940,600)
    u.scroll_to(10)
    u.view=None
    u.viewport(940,600)
    assert u.scroll_y==80
    u.viewport(940,1100)
    assert u.scroll_y==0


def test_preview_hover_and_scrollbar_timeout(monkeypatch):
    u=desktop()
    monkeypatch.setattr("desktop_ui.ImageTk.PhotoImage",lambda im:im)
    u.viewport(940,600)
    u.pin_visible=False
    u.draw_pin()
    u.show_pin_at(100,100)
    assert u.pin_visible
    u.show_pin_at(100,30)
    assert not u.pin_visible
    u.fade_pin(u.cv,0)
    u.cv.itemconfigure.assert_called_with("pin",state="hidden",image=u.pin_photo)
    u.draw_scrollbar()
    u.hide_scrollbar()
    u.cv.delete.assert_called_with("scrollbar")
    u.cv.delete.reset_mock()
    u.scroll_drag=0
    u.hide_scrollbar()
    u.cv.delete.assert_not_called()

def test_hidden_preview_releases_surface_and_restores_on_scroll():
    u=desktop()
    u.board=True
    u.app.preview_visible=True
    u.viewport(1363,790)
    u.sync_visibility()
    assert u.preview_active
    u.scroll_to(u.scroll_limit)
    assert not u.preview_active and u.picture is None and u.app.image is None
    u.scroll_to(0)
    assert u.preview_active and u.app.preview_due==0
    u.app.preview_pinned=True
    u.viewport(1363,790)
    u.scroll_to(u.scroll_limit)
    assert u.preview_in_view()
    u.view="settings"
    assert not u.preview_in_view()


def test_reading_patch_only_updates_one_pane():
    from PIL import Image
    from reader import Reader
    a=Reader.__new__(Reader)
    a._ui=Mock()
    a.music=False
    a.image=Image.new("RGB",(1920,480),"black")
    a.preview_dial=("右侧",None,None,"")
    patch=Image.new("RGB",(640,480),"red")
    a.draw_preview((patch,("左侧",None,None,"")))
    a._ui.preview.assert_not_called()
    a.draw_preview((patch,a.preview_dial))
    a._ui.preview.assert_called_once_with(patch,1280)
    assert a.image.getpixel((1279,0))==(0,0,0)
    assert a.image.getpixel((1280,0))==(255,0,0)


def test_bounded_glyph_cache_and_release():
    import reading_tools as rt
    from reader import reading_page
    rt.release_fonts()
    reading_page.cache_clear()
    reading_page(("明月明月明月",),32,"黑色",rt.Layout(spacing=1))
    stats=rt._ink.cache_info()
    assert stats.maxsize<=320 and stats.hits>=4
    rt.release_fonts()
    assert rt._ink.cache_info().currsize==0
