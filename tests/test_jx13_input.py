from desktop_controls import VolumeMatch
from hotkeys import NEXT, PREVIOUS, SWITCH
from jx13_input import Gesture


def test_center_edge():
    g = Gesture()
    for _ in range(2):
        assert g.media(bytes([1, 32, 0])) == SWITCH
        assert g.media(bytes([1, 32, 0])) is None
        assert g.media(bytes([1, 0, 0])) is None


def test_side_and_drag():
    for x, y, expected in [(0, 0, NEXT), (29, 0, PREVIOUS), (0, 29, PREVIOUS),
                           (-29, 0, NEXT), (0, -29, NEXT)]:
        g = Gesture()
        assert g.mouse(1, 0, 0) is None
        assert g.mouse(0, x, y) is None
        assert g.mouse(2, 0, 0) == expected
        assert g.mouse(0, -x, -y) is None


def test_volume_multiple_sources():
    gate = VolumeMatch()
    gate.remote.append((3816968, 0))
    gate.pending.extend([(3816968, 0), (3816968, 0), (3816969, 0)])
    assert gate.flush(.05) == 2
    assert gate.flush(.1) == 0


def test_hotkey_can_arrive_first():
    gate = VolumeMatch()
    gate.pending.append((42, 0))
    assert gate.flush(.01) == 0
    gate.remote.append((42, .015))
    assert gate.flush(.05) == 0


def test_unrelated_volume():
    gate = VolumeMatch()
    gate.remote.append((42, 0))
    gate.pending.append((42, 2))
    assert gate.flush(2.1) == 1
