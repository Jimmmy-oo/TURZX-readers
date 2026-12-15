import jx13_filter as jf


def test_filter_only_in_reading(monkeypatch):
    calls = []
    def fetch(handle, code, unused, size, out, length, used, async_ptr):
        assert handle == 19 and code == 0x22e44c and length == 32
        out[:3] = [1, 2, 3]
        used._obj.value = 3
        return True
    monkeypatch.setattr(jf, "_open", lambda *args: calls.append("open") or 19)
    monkeypatch.setattr(jf, "_close", calls.append)
    monkeypatch.setattr(jf, "_io", fetch)
    driver = jf.LocalFilter()
    assert driver.poll() == () and not calls
    driver.set_reading(True)
    assert driver.poll() == (1, 2)
    assert driver.poll() == (1, 2)
    driver.set_reading(False)
    assert driver.poll() == () and calls == ["open", 19]


def test_filter_missing_and_reconnect(monkeypatch):
    now = [0]
    handles = iter([jf.W.HANDLE(-1).value, 20])
    closed = []
    monkeypatch.setattr(jf, "monotonic", lambda: now[0])
    monkeypatch.setattr(jf, "_open", lambda *args: next(handles))
    monkeypatch.setattr(jf, "_close", closed.append)
    monkeypatch.setattr(jf, "_io", lambda *args: False)
    driver = jf.LocalFilter()
    driver.set_reading(True)
    for _ in range(10):
        assert driver.poll() == () and not closed
    now[0] = 6
    assert driver.poll() == () and closed == [20]
    assert driver.handle is None
