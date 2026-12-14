import pytest

from hotkeys import NEXT, PREVIOUS, SWITCH
from jx13_input import Gesture, is_jx13


@pytest.mark.parametrize(("dx", "dy", "action"), [
    (0, 29, PREVIOUS), (29, 0, PREVIOUS),
    (0, -29, NEXT), (-29, 0, NEXT),
])
def test_direction_comes_from_held_motion_not_recenter(dx, dy, action):
    gesture = Gesture()
    assert gesture.mouse(1, 0, 0) is None
    for _ in range(5):
        assert gesture.mouse(0, dx, dy) is None
    assert gesture.mouse(2, 0, 0) == action
    for _ in range(5):
        assert gesture.mouse(0, -dx, -dy) is None


def test_identical_physical_clicks_advance_once_each():
    gesture = Gesture()
    for _ in range(2):
        assert gesture.mouse(1, 0, 0) is None
        assert gesture.mouse(2, 0, 0) == NEXT
    assert gesture.mouse(2, 0, 0) is None


def test_center_media_report_switches_once_until_release():
    gesture = Gesture()
    assert gesture.media(b"\x01\x10\x00") is None
    assert gesture.media(b"\x01\x20\x00") == SWITCH
    assert gesture.media(b"\x01\x20\x00") is None
    assert gesture.media(b"\x01\x00\x00") is None
    assert gesture.media(b"\x01\x20\x00") == SWITCH


def test_identifies_bluetooth_hid_collections_of_jx13():
    mouse = (r"\\?\HID#{00001812-0000-1000-8000-00805f9b34fb}"
             r"_Dev_VID&02248a_PID&8251_REV&0001_example&Col02")
    assert is_jx13(mouse)
    assert is_jx13(mouse.replace("Col02", "Col01"))
    assert not is_jx13(mouse.replace("PID&8251", "PID&8252"))
    assert not is_jx13(r"\\?\HID#VID_248A&PID_8251")
