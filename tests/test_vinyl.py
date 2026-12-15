import io
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
import live_video
import vinyl
import reader
import music_panel

def test_two_whole_turns_and_independent_cursors():
    clip=vinyl.Clip()
    for i in range(vinyl.COUNT):
        clip.append(vinyl.AUD+b"\x10\0\0\1\x65"+i.to_bytes(2,"big"))
    clip.finish()
    assert clip.error is None
    with clip.open("rb") as file:
        assert file.read(4)==b"\0\0\0\1"
        for _ in range(2):
            file.seek(0)
            assert list(live_video.units(file))==clip.frames
    assert clip.open("rb").read1(65536)==clip.frames[0]


def test_reject_partial_turn():
    clip=vinyl.Clip()
    with pytest.raises(ValueError):
        clip.append(b"invalid")
    clip.append(vinyl.AUD+b"one")
    clip.finish()
    assert clip.error
    with pytest.raises(OSError):
        clip.open("rb").read1(65536)


@pytest.mark.parametrize("flip",[True,False])
def test_rotation_overlay_is_transparent_and_lyric_is_visible(flip):
    v=("playing","Music","Artist",3,180,("First line","Next line",3))
    upper=music_panel.render_music(v,foreground=True)
    assert upper.crop((0,0,470,480)).getbbox() is None
    assert upper.crop((990,0,1920,480)).getbbox()
    assert upper.crop((480,330,910,440)).getbbox()
    assert Image.open(io.BytesIO(reader.encode_overlay(upper,flip))).size==(480,1920)


def test_same_artwork_not_rebuilt_after_seek(monkeypatch):
    app=reader.Reader.__new__(reader.Reader)
    app.turn=None
    app.player=Mock()
    app.player.present.return_value=("playing",500)
    turn=Mock()
    turn.clip=Mock(error=None,done=True,frames=list(range(vinyl.COUNT)))
    turn.key=("Music","Artist","Album","cover",True)
    factory=Mock(return_value=turn)
    monkeypatch.setattr(vinyl,"Turn",factory)
    details=("cover","Album","","",1)
    frame=Mock(preview=False,flip=True,notice="")
    for pos in (1.,112.,2.):
        v=("playing","Music","Artist",pos,150,("line","next",1))
        assert app.show_turn(frame,v,details).interval==125
    factory.assert_called_once()
    app.player.stream_asset=turn.clip
    app.stop_turn(keep=True)
    assert app.turn is turn
    app.player.suspend.assert_called_once()
    app.stop_turn()
    turn.close.assert_called_once()
    assert app.turn is None
