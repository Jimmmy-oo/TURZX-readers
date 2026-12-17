from pathlib import Path
import sys
from unittest.mock import Mock
import tkinter as tk
import reader
import reader_update


def test_native_tray_deferred_until_first_show(tmp_path,monkeypatch):
    monkeypatch.setattr(reader,'APP_DIR',tmp_path)
    monkeypatch.setattr(reader,'STATE',tmp_path/'demo.json')
    monkeypatch.setattr(reader,'BOOK_CACHE',tmp_path/'books')
    monkeypatch.setattr(reader,'DesktopControls',Mock())
    monkeypatch.setattr(reader.Reader,'start_hotkeys',Mock())
    monkeypatch.setattr(reader.Reader,'queue_frame',Mock())
    monkeypatch.setattr(reader.Reader,'schedule_status',Mock())
    monkeypatch.setattr(reader,'catalog',Mock(return_value={}))
    monkeypatch.setattr(tk.Menu,'tk_popup',Mock())
    monkeypatch.setattr(reader_update,'check',Mock())
    window=reader.TrayRoot()
    app=reader.Reader(window)
    app.desktop.session_locked=False
    try:
        app.select_screen_mode(True)
        assert not window._tkloaded and app._ui is None
        reader.catalog.assert_not_called()
        path=tmp_path/'demo.txt'
        path.write_text("第1章 试读\n"+"这是测试用的正文。\n"*30,encoding='utf8')
        app.open_book(path,start_display=False)
        app.tray_mode("reading")
        assert not window._tkloaded and app.lines
        app.show_window()
        window.geometry("+7200+80")
        window.update()
        assert window._tkloaded and window.state()=="normal"
        reader.catalog.assert_called_once()
        app.ui.open_panel("settings")
        app.ui.paint()
        app.update_menu()
        assert not app.auto_updates
        app.updates_popup.invoke(2)
        assert app.auto_updates and app.update_timer
        reader_update.check.assert_called_once_with(app,automatic=True)
        app.updates_popup.invoke(2)
        assert not app.auto_updates and app.update_timer is None
        app.minimize_to_background()
        assert window.state()=="withdrawn" and app.screen_mode=="reading"
    finally:
        app.close()
