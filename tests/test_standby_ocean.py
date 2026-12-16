from unittest.mock import Mock
import pytest
import reader as r
from fullscreen_theme import FullscreenTheme

@pytest.mark.parametrize('flip', [True,False])
def test_ocean_selection(tmp_path,monkeypatch,flip):
    monkeypatch.setattr(r,'APP_DIR',tmp_path)
    a=Mock()
    a.lock_scene.get.return_value='海洋馆'
    a.theme_flip.get.return_value=flip
    path=tmp_path/'standby'/('ocean-flip.h264' if flip else 'ocean-normal.h264')
    assert r.Reader.standby_source(a)==('loop',None)
    path.parent.mkdir()
    path.touch()
    assert r.Reader.standby_source(a)==('loop',None)
    path.write_bytes(b'video')
    key=r.Reader.standby_source(a)
    assert key==('loop',path)
    player=Mock()
    player.standalone.return_value=('sd',5000)
    theme=FullscreenTheme(tmp_path,player,None,None)
    assert theme.present(key,flip,None,0).interval==5000
    player.standalone.assert_called_once_with(path)
    a.lock_scene.get.return_value='魅蓝'
    assert r.Reader.standby_source(a)==('loop',None)
    theme.open(('loop',None),flip)
    assert theme.asset==r.sd_theme.native_clip(r.sd_theme.FULL,flip)
