from types import SimpleNamespace
from unittest.mock import Mock
import tkinter as tk
import reader, chapters, hotkeys


def test_inline_chapter_controls(monkeypatch,tmp_path):
    monkeypatch.setattr(reader,"STATE",tmp_path/"state.json")
    monkeypatch.setattr(reader,"BOOK_CACHE",tmp_path/"books")
    monkeypatch.setattr(reader,"DesktopControls",Mock())
    monkeypatch.setattr(reader,"catalog",lambda folder:{})
    root=tk.Tk()
    root.geometry("940x740+3000+120")
    app=reader.Reader(root)
    app.queue_frame=Mock()
    app.autosend=True
    app.start_hotkeys=Mock()
    page=app.ui
    box=page.chapter
    path=tmp_path/"示例书.txt"
    path.write_text("".join("第%d章 星河\n"%i+"清晨。\n"*12 for i in (1,17,170,2062)),encoding="utf8")
    try:
        app.open_book(path)
        root.update()
        page.paint()
        for item in chapters.scan(path,app.encoding,app.chapter_cancel):
            app.chapter_by_number[item.number]=item
            app.chapter_by_title[item.title]=item
        root.update()
        assert box.entry.winfo_ismapped() and not box.opened
        box.entry.focus_force()
        root.update()
        def type_query(q):
            box.entry.focus_force()
            root.update()
            box.query.set(q)
            root.update()
        type_query("17")
        assert len(box.matches)==1 and box.matches[0].startswith("第17章")
        assert box.panel.winfo_ismapped()
        assert not any(isinstance(c,tk.Toplevel) for c in root.winfo_children())
        box.entry.event_generate("<Return>")
        root.update()
        assert app.lines[0].startswith("第17章")
        assert not box.opened
        type_query("999")
        box.submit()
        assert not box.matches and app.lines[0].startswith("第17章")
        type_query("星河")
        before=app.history.copy()
        app.desktop_key(hotkeys.NEXT)
        assert box.result.curselection()==(1,) and app.history==before
        app.desktop_key(hotkeys.PREVIOUS)
        assert box.result.curselection()==(0,)
        x,y,w,h=box.result.bbox(2)
        box.click(SimpleNamespace(y=y+2))
        assert app.lines[0].startswith("第170章")
        type_query("第2062章")
        x,y=page.project(636,428)
        page.press(SimpleNamespace(x=x,y=y))
        root.update()
        assert app.lines[0].startswith("第2062章")
        assert not box.opened
        page.mode("fullscreen")
        root.update()
        assert not box.entry.winfo_ismapped()
        app.focus_chapter()
        root.update()
        assert box.editing() and app.screen_mode=="reading"
        box.cancel()
        root.update()
        page.open_panel("library")
        root.update()
        assert not box.entry.winfo_ismapped()
    finally:
        app.close()
