from unittest.mock import Mock
import pytest
import installation
import turzx_usb as usb


def test_remote_option(tmp_path):
    assert installation.remote_enabled(tmp_path)
    for flag, expected in [(b"0",False),(b"1\r\n",True),(b"bad",False)]:
        (tmp_path/"jx13.cfg").write_bytes(flag)
        assert installation.remote_enabled(tmp_path) is expected


@pytest.mark.parametrize("paths,error,code",[
    ([],None,10), (["a","b"],None,11), (["a"],None,0),
    (["a"],OSError(5,"busy"),12), (["a"],OSError(31,"driver"),13)])
def test_installer_probe(monkeypatch,paths,error,code):
    session=Mock(side_effect=error)
    monkeypatch.setattr(usb,"interface_paths",lambda:paths)
    monkeypatch.setattr(usb,"UsbSession",session)
    assert installation.check_device()==code
    if not code:
        session.return_value.close.assert_called_once_with()
        assert len(session.return_value.method_calls)==1
    elif code in (10,11):
        session.assert_not_called()


def test_non_chinese_windows_font(tmp_path):
    (tmp_path/"segoeui.ttf").touch()
    assert installation.system_font(tmp_path).endswith("segoeui.ttf")
