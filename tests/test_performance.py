"""Performance and recovery invariants, without reading the user's device or books."""
from types import SimpleNamespace as NS
from unittest.mock import Mock
import ctypes
import struct
from pathlib import Path

import pytest
import sd_theme as sd
import live_video as live
import ai_panel
import reader
import desktop_controls as controls


def test_only_target_interface_is_matched():
    for pid,expected in (("0088",True),("0100",False)):
        path=("USB#VID_1CBE&PID_"+pid+"#abc\0").encode("utf-16le")
        buf=ctypes.create_string_buffer(struct.pack("<II20x",28+len(path),5)+path)
        assert controls.panel_change(ctypes.addressof(buf)) is expected
    assert not controls.panel_change(0)


def test_replug_coalesces_backoff():
    app=reader.Reader.__new__(reader.Reader)
    app.root=Mock()
    app.resume_job=None
    app.closing=app.autosend=False
    app.reconnect_job=9
    app.root.after.side_effect=[11,12]
    app.panel_changed(False)
    app.panel_changed(True)
    assert [c.args[0] for c in app.root.after_cancel.call_args_list]==[9,11]
    assert app.resume_job==12 and app.reconnect_job is None
    app.retry_sd=Mock()
    app.resume_display()
    app.retry_sd.assert_called_once()


def test_cached_overlay_after_disconnect(monkeypatch):
    sent=Mock()
    monkeypatch.setattr(sd,"display_image",sent)
    p=sd.Player()
    p.update_overlay("page",lambda:b"abc")
    p.update_overlay("page",lambda:b"abc")
    p.retry()
    p.update_overlay("page",lambda:b"abc")
    assert sent.call_count==2


def test_dashboard_static_key():
    records=(("Codex",(("task_complete",120),)),("agy",None))
    assert ai_panel.display_key(records,130)==ai_panel.display_key(records,141)
    assert ai_panel.display_key(records,130)!=ai_panel.display_key(records,180)
    active=(("Codex",(("task_started",120),)),)
    assert ai_panel.display_key(active,130)!=ai_panel.display_key(active,131)


@pytest.mark.parametrize("backend",["x264","qsv","nvenc"])
def test_encoder_settings(backend):
    codec,format=live.settings(backend,32)
    if backend=="x264":
        assert "keyint=32:" in codec[-1] and "ref=1" in codec[-1]
    else:
        assert codec[codec.index("-bf")+1]=="0" and codec[codec.index("-refs")+1]=="1"
        assert format=="nv12"


def test_stream_validation():
    n=b"\0\0\1"
    i=live.AUD+b"\x10"+n+b"\x67"+n+b"\x68"+n+b"\x65"
    p=live.AUD+b"\x30"+n+b"\x41"
    live.validate(i,True)
    live.validate(p,False)
    for bad in (i[4:],p,live.AUD+n+b"\x65",live.AUD):
        with pytest.raises(ValueError):
            live.validate(bad,True)


def test_card_reuse_and_chunked_export(monkeypatch):
    monkeypatch.setattr(sd,"storage",lambda:(30_000_000,0,30_000_000))
    data=[b"A"*(sd.CHUNK_SIZE-1),b"B"*3]
    total=sum(map(len,data))
    clip=NS(frames=data,done=True,error=None,st_size=total)
    sizes=Mock(side_effect=[0,total,total])
    send=Mock()
    monkeypatch.setattr(sd,"remote_size",sizes)
    monkeypatch.setattr(sd,"request",send)
    monkeypatch.setattr(sd,"ensure_video_folder",Mock())
    name=sd.install_turn(clip)
    assert sd.install_turn(clip)==name
    assert name.startswith("reader-vinyl-")
    calls=send.call_args_list
    assert [c.args[0] for c in calls]==[38,39,39]
    assert b"".join(c.args[1] for c in calls[1:])==b"".join(data)
    assert [c.kwargs["arguments"][-1] for c in calls[1:]]==[0,1]
    clip.done=False
    with pytest.raises(ValueError):
        sd.install_turn(clip)


def test_sd_0029_no_live_png(monkeypatch):
    import turzx_usb
    version=Mock(return_value="turzx_0001_0029")
    monkeypatch.setattr(turzx_usb,"panel_version",version)
    p=sd.Player()
    assert not p.can_combine() and not p.can_combine()
    version.assert_called_once()
    p.retry()
    version.return_value="turzx_other"
    assert p.can_combine()


def test_no_sd_switch_from_delta(monkeypatch,tmp_path):
    import turzx_usb
    p=sd.Player()
    p.activate=Mock(return_value=False)
    p.delta=Mock()
    old=p.delta
    p.stream_asset=tmp_path/"test.h264"
    clear=Mock()
    monkeypatch.setattr(turzx_usb,"clear_overlay",clear)
    monkeypatch.setattr(sd,"PacedStream",Mock())
    assert "USB" in p.standalone(p.stream_asset)[0]
    old.close.assert_called_once()
    clear.assert_called_once()


def test_delta_plane_and_recovery(monkeypatch,tmp_path):
    p=sd.Player()
    a=tmp_path/"test.h264"
    cfg=(tmp_path,"qsv")
    fake=Mock()
    fake.video.fps=32
    fake.pump.return_value=500
    make=Mock(return_value=fake)
    monkeypatch.setattr(live,"DeltaStream",make)
    png=Mock(side_effect=[b"initial",b"changed",b"fallback"])
    display=Mock()
    monkeypatch.setattr(sd,"display_image",display)
    for key in ["one","one","two"]:
        assert "差分" in p.present(a,key,png,fps=32,delta=cfg)[0]
    make.assert_called_once()
    assert fake.latest==b"changed" and png.call_count==2 and not display.called
    fake.pump.side_effect=sd.DeviceUnavailable()
    with pytest.raises(sd.DeviceUnavailable):
        p.present(a,"two",png,fps=32,delta=cfg)
    fake.pump.side_effect=OSError()
    normal=Mock(rate=32)
    monkeypatch.setattr(sd,"PacedStream",Mock(return_value=normal))
    assert "回退" in p.present(a,"two",png,fps=32,delta=cfg)[0]
    fake.close.assert_called_once()
    display.assert_called_once_with(b"fallback")
    assert p.delta_failed
    p.retry()
    assert not p.delta_failed


def test_booting_and_overload():
    stream=live.DeltaStream.__new__(live.DeltaStream)
    stream.error=None
    stream.video=NS(error=None,slow_windows=1)
    assert stream.pump()==500
    stream.video.slow_windows=2
    with pytest.raises(OSError):
        stream.pump()



def test_disconnected_probe_never_opens_and_resets_backoff(monkeypatch):
    from concurrent.futures import Future
    app=reader.Reader.__new__(reader.Reader)
    app.closing=app.autosend=False
    app.retries=9
    app.absent_since=None
    app.root=Mock()
    app.retry_sd=Mock()
    pending=Future()
    app.reconnect(pending)
    assert app.root.after.call_args.args[0]==75
    pending.set_result([])
    app.reconnect(pending)
    assert app.root.after.call_args.args[0]==500
    app.retry_sd.assert_not_called()
    found=Future()
    found.set_result(["panel"])
    app.reconnect(found)
    assert app.retries==0 and app.absent_since is None
    app.retry_sd.assert_called_once()
