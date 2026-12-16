from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import reader as r
import sd_theme as sd


def test_ocean_cache_validates_file_and_rejects_damaged_entry(tmp_path,monkeypatch):
    asset=tmp_path/"standby"/"ocean-flip.h264"
    asset.parent.mkdir()
    asset.write_bytes(b"one")
    expected="reader-ocean-flip-"+sha256(b"one").hexdigest()[:14]+".h264"
    assert sd.video_name(asset)==expected
    if not asset.stat().st_ino:
        return
    sd._video_name.cache_clear()
    with monkeypatch.context() as m:
        m.setattr(sd,"sha256",Mock(side_effect=AssertionError("reread")))
        assert sd.video_name(asset)==expected
    cache=tmp_path/".theme-cache"/(asset.name+".sha256")
    cache.write_bytes(b"\xffbad")
    sd._video_name.cache_clear()
    assert sd.video_name(asset)==expected
    asset.write_bytes(b"changed")
    assert sd.video_name(asset)!=expected
    other=tmp_path/"other.h264"
    other.write_bytes(b"other")
    sd.video_name(other)
    assert list(cache.parent.iterdir())==[cache]


def test_read_only_cache_still_resolves_video(tmp_path):
    (tmp_path/".theme-cache").write_bytes(b"file")
    asset=tmp_path/"standby"/"ocean-normal.h264"
    asset.parent.mkdir()
    asset.write_bytes(b"two")
    assert sha256(b"two").hexdigest()[:14] in sd.video_name(asset)


def test_stable_watchdog_and_replay(monkeypatch,tmp_path):
    now=[0.]
    monkeypatch.setattr(sd,"time",SimpleNamespace(monotonic=lambda:now[0]))
    monkeypatch.setattr(sd,"storage",lambda:(True,))
    monkeypatch.setattr(sd,"install",lambda a:"clip.h264")
    monkeypatch.setattr(sd,"stop",Mock())
    play=Mock()
    flag=Mock(side_effect=[1,0])
    monkeypatch.setattr(sd,"play",play)
    monkeypatch.setattr(sd,"playback_flag",flag)
    asset=tmp_path/"a.h264"
    p=sd.Player()
    assert p.standalone(asset)[1]==5000
    now[0]=.1
    assert p.standalone(asset)[1]==5000
    flag.assert_not_called()
    now[0]=5.1
    assert p.standalone(asset)[1]==10000
    now[0]=15.2
    assert p.standalone(asset)[1]==5000
    assert play.call_count==2 and flag.call_count==2


def test_loop_heartbeat_uses_prepared_frame():
    a=Mock()
    a.closing=False
    a.autosend=True
    a.refresh_interval=10000
    a.frame=r.ScreenOutput((),True,True,0,("loop",None),False)
    a.future=None
    r.Reader.refresh_theme(a)
    a.queue_frame.assert_called_once()
    a.compose.assert_not_called()
    a.full_player.key=(a.frame.source,True)
    r.Reader.send_current_frame(a,a.frame)
    a.full_player.present.assert_called_once()
    a.stop_audio.assert_not_called()
    a.low_priority_render.assert_not_called()
    a.refresh_interval=500
    r.Reader.refresh_theme(a)
    a.compose.assert_called_once_with(periodic=True)


@pytest.mark.parametrize("search",[True,False])
def test_session_releases_preview_and_restores_ui(search):
    a=Mock()
    a.closing=a.standby=False
    a.autosend=True
    a.save_job=None
    a._ui.chapter.visible=search
    a.lock_animation.get.return_value=True
    r.Reader.session_changed(a,True)
    assert a.image is None and a.thumb is None
    assert a._ui.release.called== (not search)
    assert a._ui.preview.called==search
    r.Reader.session_changed(a,False)
    a._ui.invalidate.assert_called_once()
    assert a.preview_due==0


@pytest.mark.parametrize("previous,current", [(125,5000),(5000,10000),(10000,500)])
def test_sd_timer_tracks_activation_and_usb_fallback(previous,current):
    a=Mock()
    a.closing=a.reset_requested=a.economical=a.dashboard=a.music=False
    a.autosend=a.standby=True
    a.refresh_interval=previous
    a.refresh_job="previous-timer"
    a.pending=None
    a.future.exception.return_value=None
    a.future.result.return_value=r.Playback("animation",None,current)
    r.Reader.check_send(a)
    a.root.after_cancel.assert_called_once_with("previous-timer")
    a.root.after.assert_called_once_with(current,a.refresh_theme)
    assert a.refresh_interval==current
