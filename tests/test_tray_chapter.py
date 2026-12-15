import time
import tkinter as tk
from unittest.mock import Mock
import reader, hotkeys, desktop_controls as win


def test_hotkey_lifetime(monkeypatch):
    api=win.DesktopControls.__new__(win.DesktopControls)
    api.hwnd=123
    api.chapter_registered=False
    register=Mock(side_effect=[False,True])
    release=Mock()
    monkeypatch.setattr(win,"register_key",register)
    monkeypatch.setattr(win,"unregister_key",release)
    api.set_chapter_key(True)
    assert not api.chapter_registered
    api.set_chapter_key(True)
    api.set_chapter_key(True)
    assert register.call_count==2 and api.chapter_registered
    register.assert_called_with(123,win.CHAPTER_ID,0x4002,ord("G"))
    api.set_chapter_key(False)
    api.set_chapter_key(False)
    release.assert_called_once_with(123,win.CHAPTER_ID)


def test_tray_chapter(monkeypatch,tmp_path):
    monkeypatch.setattr(reader,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(reader,"BOOK_CACHE",tmp_path/"books")
    monkeypatch.setattr(reader,"DesktopControls",Mock())
    monkeypatch.setattr(reader,"catalog",lambda folder:{})
    r=tk.Tk()
    r.withdraw()
    a=reader.Reader(r)
    a.queue_frame=Mock()
    a.autosend=True
    a.start_hotkeys=Mock()
    a.compose=Mock()
    try:
        a.desktop.set_chapter_key.assert_called_with(True)
        a.open_dialog=Mock()
        a.desktop.on_chapter()
        a.open_dialog.assert_called_once()
        path=tmp_path/"示例书.txt"
        path.write_text("".join("第%d章 星河\n"%i+"清晨。\n"*12 for i in (1,17,170,2062)),encoding="utf8")
        a.select_screen_mode(True)
        a.open_book(path,start_display=False)
        assert a.chapter_key is None
        count=len(a.chapter_note.trace_info())
        a.open_chapter()
        b=a.tray_search
        r.update()
        assert r.state()=="withdrawn" and b.win.winfo_ismapped()
        assert r.grab_current() is b.win
        b.query.set("17")
        a.open_chapter()
        assert a.tray_search is b and b.entry.selection_present()
        b.submit()
        until=time.monotonic()+3
        while a.tray_search and time.monotonic()<until:
            r.update()
            time.sleep(.015)
        assert a.tray_search is None and r.grab_current() is None
        assert a.screen_mode=="reading" and a.lines[0].startswith("第17章")
        assert len(a.chapter_note.trace_info())==count
        before=a.history.copy()
        a.open_chapter()
        b=a.tray_search
        r.update()
        b.query.set("999")
        b.submit()
        assert not b.matches and a.tray_search is b
        b.query.set("星河")
        a.desktop_key(hotkeys.NEXT)
        assert b.result.curselection()==(1,) and a.history==before
        b.cancel()
        assert a.history==before and r.state()=="withdrawn"
        a.select_screen_mode(True,music=True)
        a.open_chapter()
        a.tray_search.cancel()
        assert a.screen_mode=="music" and a.history==before
        a.open_chapter()
        a.tray_search.query.set("第2062章")
        a.tray_search.submit()
        assert a.screen_mode=="reading" and a.lines[0].startswith("第2062章")
        assert r.state()=="withdrawn"
        a.open_chapter()
        a.show_window()
        r.update()
        assert a.tray_search is None
        a.desktop.set_chapter_key.assert_called_with(False)
        a.minimize_to_background()
        r.update()
        a.desktop.set_chapter_key.assert_called_with(True)
        a.hotkey_pair=("Ctrl+G","Down","End")
        a.sync_chapter_key()
        a.desktop.set_chapter_key.assert_called_with(False)
        a.open_chapter()
    finally:
        a.close()
