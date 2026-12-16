import json
from unittest.mock import Mock, call
import pytest
import reader as r
import turzx_usb as usb


def test_light_protocol(monkeypatch):
    write = Mock(return_value=b"\x0e\xc8")
    monkeypatch.setattr(usb, "_transfer", write)
    for v in (0,1,100):
        usb.set_brightness(v)
    for v in (-1,101,False,1.5):
        with pytest.raises(ValueError):
            usb.set_brightness(v)
    assert write.call_args_list == [call(14,arguments=bytes([v])) for v in (0,1,100)]
    write.return_value = b"\x0e\x00"
    with pytest.raises(OSError):
        usb.set_brightness(50)


def test_light_dedup(monkeypatch):
    a = r.Reader.__new__(r.Reader)
    send = Mock()
    monkeypatch.setattr(r, "set_brightness", send)
    for v in [100,100,70,70,0,0,70]:
        a.apply_light(v)
    assert send.call_args_list == [call(v) for v in [100,70,0,70]]
    send.side_effect = OSError()
    with pytest.raises(OSError):
        a.apply_light(90)
    assert a.applied_light == 70


def test_power_preferences_and_lock(monkeypatch,tmp_path):
    monkeypatch.setattr(r, "STATE", tmp_path/"state.json")
    monkeypatch.setattr(r, "BOOK_CACHE", tmp_path/"books")
    monkeypatch.setattr(r, "DesktopControls", Mock())
    monkeypatch.setattr(r, "catalog", lambda folder:{})
    root = r.tk.Tk()
    root.withdraw()
    a = r.Reader(root)
    a.desktop.session_locked = False
    a.queue_frame = Mock()
    try:
        a.select_screen_mode(True)
        assert a.reading_light == a.full_light == 100
        assert a.exit_off and not a.lock_off and a.lock_scene.get()=="海洋馆"
        a.change_light(65)
        for mode in ("music","ai"):
            a.screen_mode = mode
            assert a.brightness() == 65
        a.screen_mode = "reading"
        a.change_light(0)
        assert a.brightness() == 1
        a.change_light(43)
        a.select_screen_mode(True)
        a.session_changed(True)
        assert a.standby and not a.screen_off and a.frame.standby
        a.session_changed(False)
        a.desktop.on_power()
        assert a.screen_off and a.desktop.screen_off and a.frame.source == ("off",None)
        assert a.refresh_job is None and a.status_job is None
        a.desktop.clear_keys.assert_called()
        a.parked = True
        a.queue_frame.reset_mock()
        a.session_changed(True)
        a.session_changed(False)
        assert a.screen_off
        a.queue_frame.assert_not_called()
        a.toggle_power()
        assert not a.screen_off and not a.parked and a.refresh_job
        a.set_lock_policy("直接息屏")
        a.session_changed(True)
        assert a.screen_off and a.frame.source == ("off",None)
        a.session_changed(False)
        assert not a.screen_off and a.brightness() == 65
        a.set_exit_policy("SD 卡循环待机动画")
        prefs = json.loads(r.STATE.read_text("utf8"))["_preferences"]
        assert prefs["lock_off"] and not prefs["exit_off"]
        assert (prefs["full_brightness"],prefs["reading_brightness"]) == (65,43)
        assert prefs["lyric_delays_ms"] == a.full_player.lyrics.offsets
    finally:
        a.took_screen = False
        a.close()
