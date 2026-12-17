import ctypes
import math
import cpu_temperature as temp
from vendor_theme import readings
from telemetry import Readings


def test_honor_ec_priority_and_invalid_firmware_values():
    assert temp.ec_celsius(3312)==58
    for raw in (0,2732,3020,3030,65535):
        assert temp.ec_celsius(raw) is None
    values = Readings(ec_cpu=58,core_temps=(65,66))
    assert values.cpu_temp==58 and values.core_max==66
    assert readings(values,"test")["CPUTEMP"]==(58,"°C",100)
    assert Readings(ec_cpu=58).core_max is None


def test_shared_structure_and_units():
    data = temp.SharedData()
    assert ctypes.sizeof(data) == 4740
    assert temp.decode(data) == ((), None)
    data.cores, data.sockets, data.name = 4, 1, b"Intel"
    data.temp[:4] = [45, 58, math.nan, -1]
    data.version, data.power_supported, data.power[0] = 2, 1, 13.5
    assert temp.decode(data) == ((45, 58, None, None),13.5)
    data.fahrenheit = 1
    data.temp[0] = 122
    assert temp.decode(data)[0][0] == 50
    data.delta = 1
    assert temp.decode(data) == ((),None)
    data.temp[0], data.tjmax[0] = 72, 100
    assert temp.decode(data)[0][0] == 60
    data.cores = 257
    assert temp.decode(data) == ((),None)


def test_source_disconnect(monkeypatch):
    import telemetry as t
    from unittest.mock import Mock
    monkeypatch.setattr(t,"_nvml",Mock(side_effect=OSError))
    monkeypatch.setattr(temp,"honor_cpu_zone",lambda:False)
    monitor = Mock()
    monitor.sample.return_value = t.ExtraReadings()
    monkeypatch.setattr(t,"FullMonitor",lambda:monitor)
    source = Mock(side_effect=[((45,None,65),12), ((),None)])
    monkeypatch.setattr(temp,"sample",source)
    sensors = t.Sensors(Mock())
    sensors.sample()
    source.assert_not_called()
    first = sensors.sample(full=True)
    assert first.cpu_temp == readings(first,"test")["CPUTEMP"][0] == 65
    assert first.cpu_watts == 12
    assert first is sensors.sample(full=True)
    sensors.due = 0
    second = sensors.sample(full=True)
    assert readings(second,"test")["CPUTEMP"][0] is None
    assert second.cpu_watts is None
    sensors.close()
