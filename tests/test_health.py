from pathlib import Path
from types import SimpleNamespace
import threading
from unittest.mock import Mock
import pytest

import reader
import reader_health as rh
import turzx_usb as usb


@pytest.fixture
def state(tmp_path,monkeypatch):
    path=tmp_path/"reading-progress.json"
    monkeypatch.setattr(reader,"STATE",path)
    return path


GOOD={"_last_book":"sample","_preferences":{"font_size":32},"sample":{"history":[1,12]}}


@pytest.mark.parametrize("bad",[b"",b"{",b"[]",b"{}",b'{"_shelf":[5]}',b'{"_preferences":{"hotkeys_v2":[null]}}',b'{"corrupt":true}',b'{"_preferences":false}',b"\xff"])
def test_restore(state,bad):
    assert reader.write_state(GOOD)
    state.write_bytes(bad)
    events=[]
    assert reader.load_state(events.append)==GOOD
    assert events and "恢复" in events[0]
    assert state.with_suffix(".corrupt").read_bytes()==bad
    assert state.read_bytes()==state.with_suffix(".bak").read_bytes()
    assert reader.load_state()==GOOD


def test_missing_and_legacy(state):
    assert reader.load_state()=={} and not state.exists()
    state.write_bytes(b'{"book":{"history":[12]}}')
    assert reader.load_state()["book"]["history"]==[12]
    state.unlink()
    assert reader.load_state()["book"]["history"]==[12]
    reader.write_state(GOOD)
    state.unlink()
    assert reader.load_state()==GOOD


def test_interruption_and_double_failure(state):
    state.write_bytes(b"broken")
    state.with_suffix(".bak").write_bytes(b"broken2")
    assert reader.load_state()=={}
    assert state.with_suffix(".corrupt").read_bytes()==b"broken"
    state.with_suffix(".tmp").write_bytes(b'{"_preferences":{}}')
    assert reader.load_state()=={"_preferences":{}}
    assert state.read_bytes()==state.with_suffix(".bak").read_bytes()


@pytest.mark.parametrize("destination",[".bak",".json"])
def test_replace_failure(state,monkeypatch,destination):
    reader.write_state(GOOD)
    old=state.read_bytes()
    replace=Path.replace
    def fail(self,target):
        if target.suffix==destination:
            raise PermissionError()
        return replace(self,target)
    monkeypatch.setattr(Path,"replace",fail)
    if destination==".json":
        with pytest.raises(PermissionError):
            reader.write_state({"_preferences":{}})
        assert state.read_bytes()==old
    else:
        assert reader.write_state({"_preferences":{}}) is False
        assert state.read_bytes()!=old
    assert state.with_suffix(".bak").read_bytes()==old


def test_transfer_and_outage(tmp_path,monkeypatch):
    u=rh.Transfers()
    h=rh.Health(tmp_path/"health.log",u)
    session=Mock()
    session.exchange.side_effect=[b"ok",OSError(31,"read failed"),b"ok"]
    monkeypatch.setattr(usb,"_session",session)
    monkeypatch.setattr(usb,"transfers",u)
    h.lost("absent")
    assert usb._transfer(121)==b"ok"
    h.success()
    with pytest.raises(usb.DeviceUnavailable):
        usb._transfer(122)
    assert (u.failed,u.error_cmd,u.error_code)==(1,122,31)
    session.close.assert_called_once()
    h.lost("write")
    h.lost("removed")
    h.success()
    assert (h.dropped,h.restored)==(1,0)
    monkeypatch.setattr(usb,"_session",session)
    assert usb._transfer(121)==b"ok"
    h.success()
    h.success()
    assert u.count==2 and h.restored==1
    u.record(250_000_000)
    assert u.slow==1 and u.peak>=250_000_000
    assert "恢复 1 次" in h.describe()


def test_growth_and_false_positives(tmp_path):
    h=rh.Health(tmp_path/"health.log",rh.Transfers())
    for i in range(120):
        h.observe("reading",i*60,(220 if i%20==0 else 100,360,8,150,120,129))
    assert not h.warning and len(h.history)==11
    for i in range(10):
        h.observe("music",8000+i*60,(150+i*6,390+16*i,10+i,155+i*9,120+i*7,177))
    assert not h.warning
    h.observe("music",8600,(210,550,20,245,190,177))
    assert all(x in h.warning for x in ("私有","句柄","线程","GDI","USER"))
    for i in range(1440):
        h.observe("music",8660+i*60,(210,550,20,245,190,177))
    assert len(h.history)==11 and len(h.path.read_text(encoding="utf8").splitlines())==1


def test_diagnostics_fail_soft_and_rotate(tmp_path,monkeypatch):
    h=rh.Health(tmp_path/"health.log",rh.Transfers())
    h.path.write_bytes(b"x"*h.LIMIT)
    h.sample("reading")
    assert h.path.with_suffix(".1.log").stat().st_size==h.LIMIT
    h.path=tmp_path
    monkeypatch.setattr(rh,"resources",Mock(side_effect=OSError()))
    h.config_event("模拟")
    assert "写入失败" in h.describe()
    h.close()


def test_thread_hook(tmp_path,monkeypatch):
    hook=Mock()
    monkeypatch.setattr(threading,"excepthook",hook)
    h=rh.Health(tmp_path/"health.log",rh.Transfers())
    h.install()
    try:
        threading.excepthook(SimpleNamespace(exc_type=RuntimeError,exc_value=RuntimeError("private book text")))
        assert "RuntimeError" in h.warning and "private book text" not in h.describe()
        hook.assert_called_once()
    finally:
        h.close()
    assert threading.excepthook is hook


def test_idle_schedule(tmp_path):
    a=reader.Reader.__new__(reader.Reader)
    a.health=rh.Health(tmp_path/"health.log",rh.Transfers())
    a.screen_mode="fullscreen"
    a.root=Mock()
    a.full_player=Mock()
    a.monitor_pool=Mock()
    for i in range(3):
        a.prune_cache()
    a.monitor_pool.submit.assert_called_once()
    assert a.root.after.call_args.args[0]==60_000
    assert len(a.health.history)==3



def test_hourly_growth(tmp_path):
    h=rh.Health(tmp_path/"health.log",rh.Transfers())
    for i in range(61):
        h.observe("reading",i*60,(55+i,300,8,20,40,70+i))
    assert "长时" in h.warning and len(h.hour)==11
    h.observe("music",3700,(144,301,8,20,40,180))
    assert len(h.hour)==len(h.history)==1
