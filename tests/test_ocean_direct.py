import reader as r
import sd_theme as sd
from unittest.mock import Mock

def test_known_ocean_when_card_listing_is_incomplete(tmp_path,monkeypatch):
    monkeypatch.setattr(r,"APP_DIR",tmp_path)
    folder=tmp_path/'standby'
    folder.mkdir()
    flip=folder/'ocean-flip.h264'
    flip.write_bytes(b'video')
    normal=folder/'ocean-normal.h264'
    normal.write_bytes(b'film')
    monkeypatch.setattr(sd,'list_videos',lambda:('old.h264',))
    monkeypatch.setattr(sd,'remote_size',lambda path: 5 if 'flip' in path else 2)
    assert set(r.card_videos())=={'old.h264',sd.video_name(flip)}
    a=Mock()
    a.local_themes={}
    a.card_themes=()
    a._ui=None
    a.lock_scene.get.return_value='魅蓝'
    a.full_theme.get.return_value=r.OCEAN_THEME
    r.Reader.update_theme_choices(a)
    assert r.OCEAN_THEME in a.theme_names
    for flag,asset in [(True,flip),(False,normal)]:
        a.theme_flip.get.return_value=flag
        assert r.Reader.theme_source(a)==('loop',asset)
        assert r.Reader.standby_source(a)==('loop',None)
    assert r.Reader.theme_source(a)!=r.Reader.standby_source(a)
