import io
from unittest.mock import Mock

import pytest
from PIL import Image

import music_panel
import overlay_layers as layers
import reader


def unexpected(*args):
    raise AssertionError("unexpected fallback")


def check(image, data, flip):
    with Image.open(io.BytesIO(data)) as actual:
        assert actual.tobytes()==reader.wire_image(image,flip).tobytes()


@pytest.mark.parametrize("flip",[True,False])
def test_sparse_overlay_exact_and_bounded(monkeypatch,flip):
    strips=layers.Strips()
    image=Image.new("RGBA",(1920,480))
    spy=Mock(wraps=layers.pack)
    monkeypatch.setattr(layers,"pack",spy)
    check(image,strips.encode(image,flip,unexpected),flip)
    assert spy.call_count==1
    for i in range(3):
        # Alpha-zero RGB still matters for an exact round trip.
        image.putpixel((77,15),(13,21,i,0))
        check(image,strips.encode(image,flip,unexpected),flip)
        assert spy.call_count==2+i and len(strips.cache)==2
    image.paste(0,(64,0,128,480))
    check(image,strips.encode(image,flip,unexpected),flip)
    assert spy.call_count==4 and len(strips.cache)==1
    image.putpixel((150,300),(12,13,14,255))
    check(image,strips.encode(image,not flip,unexpected),not flip)
    assert spy.call_count==6
    strips.clear()
    assert not strips.cache


def test_overflow_returns_to_whole_frame(monkeypatch):
    image=Image.new("RGBA",(1920,480))
    strips=layers.Strips()
    monkeypatch.setattr(layers,"pack",lambda *a:(bytes(25000),1,64*layers.ROW))
    fallback=Mock(return_value=b"fallback")
    assert strips.encode(image,False,fallback)==b"fallback"
    fallback.assert_called_once_with(image,False)
    assert not strips.cache


def test_clock_and_progress_key():
    key=music_panel.progress_pixels
    assert key(1.01,600)==key(1.02,600)
    assert key(1.99,600)!=key(2.0,600)
    assert key(1.14,80)!=key(1.4,80)
    assert key(5.14,80.15)!=key(5.16,80.15)
    assert key(0,0)==(496,"00:00","--:--")


def test_music_seek_removes_old_words():
    strips=layers.Strips()
    for sec,text in ((10.1,"唱到长长的一句时跳转"),(120,"短"),(20,"")):
        view=("playing","主题","演唱",sec,180,(text,"下一句",1.5))
        image=music_panel.render_music(view,("","","翻译","上一句",.4),foreground=True)
        check(image,strips.encode(image,True,unexpected),True)


def test_hidden_window_releases_desktop_only():
    a=reader.Reader.__new__(reader.Reader)
    a.root=Mock()
    a.closing=False
    a._ui=Mock()
    a.sync_chapter_key=Mock()
    a.root.state.return_value="iconic"
    a.player=Mock()
    a.sync_window_visibility()
    a._ui.release.assert_called_once()
    assert a.preview_dial is None and not a.player.mock_calls
    a.root.state.return_value="normal"
    a._ui.board=None
    a.sync_window_visibility()
    a._ui.invalidate.assert_called_once()
    assert a.preview_due==0 and not a.player.mock_calls
