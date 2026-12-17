import gc
from unittest.mock import Mock
from types import SimpleNamespace
import pytest
import reader,desktop_ui,hotkeys
from pathlib import Path


def test_search_chapters_and_themes():
    names=["第120章 旧城","第12章 海上","第123章 明天"]
    assert desktop_ui.filtered(names,"12")[0]==names[1]
    assert desktop_ui.filtered(names,"第 12 章")==[names[1]]
    assert desktop_ui.filtered(names,"海上")==[names[1]]
    assert desktop_ui.filtered(["Earth","Demo"],"EAr")==["Earth"]


@pytest.fixture
def app(tmp_path,monkeypatch):
    monkeypatch.setattr(reader,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(reader,"BOOK_CACHE",tmp_path/"cache")
    monkeypatch.setattr(reader,"DesktopControls",Mock())
    monkeypatch.setattr(reader,"catalog",lambda path:{})
    # Finalize the previous Tk interpreter on its owner thread before creating another.
    gc.collect()
    root=reader.tk.Tk()
    root.withdraw()
    a=reader.Reader(root)
    a.path=tmp_path/"sample.txt"
    a.path.write_text("第1章 海上\n"+"山高水长\n"*30,encoding="utf8")
    a.chapter_key=(a.path,)
    a.queue_frame=Mock()
    a.autosend=True
    yield a
    a.close()


def test_mode_bar_and_restore(app):
    a=app
    ui=a.ui
    for i,m in enumerate(("fullscreen","reading","music","ai")):
        ui.p=desktop_ui.Painter()
        ui.targets=[]
        ui.modes()
        assert len(ui.targets)==4
        assert all(t[1]>295 for t in ui.targets)
        ui.targets[i][-1]()
        assert a.screen_mode==m
        assert a.frame.fullscreen==(m!="reading")
        assert a.music==(m=="music")
        assert a.dashboard==(m=="ai")
        assert len(a.active_hotkeys(a.parse_hotkeys(a.hotkey_pair)))==(3 if m=="reading" else 1)
        ui.open_panel("settings")
        assert a.screen_mode==m
        ui.back()
        assert a.screen_mode==m
    a.desktop.on_mode("fullscreen")
    assert a.screen_mode=="fullscreen"
    a.minimize_to_background()
    assert a.screen_mode=="fullscreen" and a.autosend


def test_reader_shortcuts_and_selector_grab(app,monkeypatch):
    a=app
    a.ui.mode("reading")
    assert a.commit_keys(("End","Down","End"))
    assert not a.commit_keys(("PgUp","PgDn","End"))
    selector=Mock()
    monkeypatch.setattr(a.root,"grab_current",lambda:selector)
    a.next=Mock()
    a.desktop_key(hotkeys.NEXT)
    a.next.assert_not_called()
    selector.step_selection.assert_called_once_with(1)


def test_all_pages_fit(app):
    a=app
    ui=a.ui
    for key in ("fullscreen","reading","music","ai","settings","library"):
        ui.targets=[]
        ui.content_height=(desktop_ui.control_layout(key,desktop_ui.H)[0]
                           if key in desktop_ui.CONTROL_ROWS else desktop_ui.H)
        ui.p=desktop_ui.Painter(h=ui.content_height)
        ui.toolbar()
        if key in ("settings","library"):
            ui.view=key
            ui.management()
        else:
            ui.view=None
            ui.modes()
            getattr(ui,"page_"+key)()
        for x,y,w,h,fn in ui.targets:
            assert callable(fn)
            assert 0<=x<x+w<=desktop_ui.W
            assert 0<=y<y+h<=ui.content_height
    ui.p=None

def test_success_notice_excludes_progress_and_failed_writes(app,monkeypatch):
    ui=app.ui
    ui.saved=Mock()
    app.save_progress()
    ui.saved.assert_not_called()
    app.save_settings()
    ui.saved.assert_called_once()
    with monkeypatch.context() as m:
        m.setattr(reader,"write_state",Mock(side_effect=OSError("write failed")))
        m.setattr(reader.messagebox,"showwarning",Mock())
        app.save_settings()
        reader.messagebox.showwarning.assert_called_once()
    ui.saved.assert_called_once()
