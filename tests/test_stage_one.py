import json
import os
import time
from unittest.mock import Mock

import cache_policy
import desktop_controls as dc
import hotkeys
import reader


def test_bounded_generated_caches(tmp_path):
    old = time.time()-2*86400
    books = tmp_path/"reader-cache"
    themes = tmp_path/".theme-cache"
    books.mkdir()
    themes.mkdir()
    chapter = books/("a"*64+".json")
    active = books/("b"*64+".txt")
    recent = books/("c"*64+".txt")
    manual = books/"manual.txt"
    linked = themes/("theme-"+"c"*20+".h264")
    other = themes/("reader-full-normal-"+"d"*14+".h264.mp4")
    for f in (chapter,active,recent,manual,linked,other):
        f.write_bytes(b"data")
        if f!=recent:
            os.utime(f,(old,old))
    cache_policy.trim(books,cache_policy.BOOK,16,set())
    assert chapter.exists()
    cache_policy.trim(books,cache_policy.BOOK,4,{active})
    cache_policy.trim(themes,cache_policy.THEME,4,{linked})
    assert not chapter.exists() and not other.exists()
    assert all(f.read_bytes()==b"data" for f in (active,recent,manual,linked))


def test_optional_filter_sleeps_without_driver():
    d=dc.DesktopControls.__new__(dc.DesktopControls)
    d.root=Mock()
    d.closed=False
    d.timer=None
    d.local_filter=Mock(reading=True,handle=None)
    d.local_filter.poll.return_value=()
    d.set_reading(True)
    d.root.after.assert_called_with(5000,d.poll_filter)
    d.local_filter.handle=17
    d.poll_filter()
    d.root.after.assert_called_with(10,d.poll_filter)
    d.set_reading(False)
    assert d.timer is None


def test_progress_saves_during_continuous_reading():
    a=reader.Reader.__new__(reader.Reader)
    a.root=Mock()
    a.save_job=a.dirty_since=None
    a.schedule_save()
    a.root.after.assert_called_with(2000,a.save_progress)
    a.dirty_since=time.monotonic()-16
    a.schedule_save()
    a.root.after_cancel.assert_called_once()
    a.root.after.assert_called_with(1,a.save_progress)


def test_tray_startup_prefetch_save_and_restore(tmp_path,monkeypatch):
    state=tmp_path/"state.json"
    state.write_text('{"_preferences":{"screen_mode":"fullscreen","reading_lyrics":false}}')
    monkeypatch.setattr(reader,"STATE",state)
    monkeypatch.setattr(reader,"BOOK_CACHE",tmp_path/"books")
    monkeypatch.setattr(reader,"DesktopControls",Mock())
    monkeypatch.setattr(reader,"catalog",lambda directory:{})
    root=reader.tk.Tk()
    root.withdraw()
    a=reader.Reader(root)
    a.queue_frame=Mock()
    a.compose=Mock()
    path=tmp_path/"example.txt"
    path.write_text("第1章 试读\n"+"".join(f"第{i}行 中文文本测试与长行折行。"*3+"\n" for i in range(250)),encoding="utf8")
    try:
        a.open_book(path,start_display=False)
        a.select_screen_mode(True)
        assert not a.lines and a._ui is None and a.status_job is None
        a.tray_mode("reading")
        assert a.lines[0].startswith("第1章") and a._ui is None
        a.scroll_step.set("5")
        window=a.cached_lines
        a.desktop_key(hotkeys.NEXT)
        assert window is a.cached_lines
        for i in range(30):
            a.desktop_key(hotkeys.PREVIOUS if i%4==1 else hotkeys.NEXT,remote=True)
            text,_=reader.read_lines(path,a.encoding,a.history[-1],a.layout_size,18)
            assert a.lines==text[:reader.visible_lines(a.layout_size)]
        root.after(2300,root.quit)
        root.mainloop()
        assert a.save_job is None and a._ui is None
        assert json.loads(state.read_text(encoding="utf8"))[str(path)]["line_history"]==a.history
        a.reading_ai.set(True)
        a.change_header(False,True)
        assert a.status_job
        a.tray_mode("fullscreen")
        assert a.status_job is None and a._ui is None
        a.show_window()
        root.update()
        assert a._ui is not None
        a.minimize_to_background()
        root.update()
        assert not a._ui.board and not a._ui.picture
    finally:
        a.close()
