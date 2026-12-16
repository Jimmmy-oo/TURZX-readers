import json
from pathlib import Path
import threading
from unittest.mock import Mock
import pytest
import media_import as media
import reader
import sd_library
import sd_theme as sd


def fixture_movie(root):
    folder=root/"animations"/("ab"*10)
    folder.mkdir(parents=True)
    item=media.Movie(folder,"",64,True)
    for flip in (True,False):
        item.asset(flip).write_bytes(b"sample")
    (folder/"info.json").write_text(json.dumps(dict(normal=6,flip=6,frames=64,title="样本",still=True)))
    return media.load(folder)


def test_catalog_and_names(tmp_path):
    clip=fixture_movie(tmp_path)
    assert media.catalog(tmp_path)=={clip.label:clip}
    assert clip.asset(False)!=clip.asset(True)
    for flip in (False,True):
        name=sd.video_name(clip.asset(flip))
        assert sd.owned_path(name)==sd.video_path(name)
        assert sd_library.GENERATED.fullmatch(name)
        assert sd_library.Video(name,6,False,True).removable
        assert "导入" in sd_library.describe(name)
    clip.asset(True).write_bytes(b"broken length")
    assert not media.catalog(tmp_path)


@pytest.mark.parametrize("invalid",["{}","null","[]",'{"frames":"x"}',"not json"])
def test_bad_metadata(tmp_path,invalid):
    clip=fixture_movie(tmp_path)
    (clip.folder/"info.json").write_text(invalid,encoding="utf8")
    assert not media.catalog(tmp_path)


def test_no_inadvertent_transfer(tmp_path,monkeypatch):
    clip=fixture_movie(tmp_path)
    player=sd.Player()
    monkeypatch.setattr(sd,"storage",lambda:(999999,0,999999))
    monkeypatch.setattr(sd,"remote_size",lambda p:0)
    monkeypatch.setattr(sd,"install",Mock(side_effect=AssertionError()))
    monkeypatch.setattr(sd,"play",Mock())
    assert not player.activate(clip.asset(False))
    assert not player.leave_playing(clip.asset(False))
    sd.install.assert_not_called()
    sd.play.assert_not_called()
    monkeypatch.setattr(sd,"remote_size",lambda p:6)
    assert player.leave_playing(clip.asset(False))
    sd.play.assert_called_once_with(sd.video_name(clip.asset(False)))


def test_cancel_clean_and_unsupported(tmp_path):
    src=tmp_path/"picture.jpg"
    src.write_bytes(b"unconverted")
    cancel=threading.Event()
    cancel.set()
    with pytest.raises(ValueError,match="取消"):
        media.convert(tmp_path,src,cancel,Mock())
    assert not media.catalog(tmp_path)
    assert src.read_bytes()==b"unconverted"
    with pytest.raises(ValueError):
        media.convert(tmp_path,tmp_path/"x.txt",threading.Event(),Mock())


def test_limit(tmp_path,monkeypatch):
    def large(exe,source,dest,movie,cancel,status):
        with (dest/movie.asset(False).name).open("wb") as file:
            file.truncate(media.LIMIT)
    monkeypatch.setattr(media,"encode",large)
    src=tmp_path/"file.mp4"
    src.write_bytes(b"sample")
    with pytest.raises(ValueError,match="24 MB"):
        media.convert(tmp_path,src,threading.Event(),Mock())
    assert not list((tmp_path/"animations").iterdir())


def test_selection(tmp_path):
    clip=fixture_movie(tmp_path)
    a=reader.Reader.__new__(reader.Reader)
    a.movies={clip.label:clip}
    a.lock_scene=a.full_theme=Mock()
    a.lock_scene.get.return_value=clip.label
    a.theme_flip=Mock()
    for flip in (True,False):
        a.theme_flip.get.return_value=flip
        assert a.standby_source()==a.theme_source()==("loop",clip.asset(flip))


def test_failed_copy_does_not_overwrite(tmp_path,monkeypatch):
    clip=fixture_movie(tmp_path)
    a=reader.Reader.__new__(reader.Reader)
    a.parked=a.closing=a.standby=False
    a.card_epoch=0
    monkeypatch.setattr(sd,"storage",lambda:(9999999,0,9999999))
    monkeypatch.setattr(sd,"remote_size",lambda p:5)
    monkeypatch.setattr(sd,"install",Mock())
    with pytest.raises(ValueError,match="长度异常"):
        a.copy_movie(clip,False,0)
    with pytest.raises(ValueError,match="连接"):
        a.copy_movie(clip,False,1)
    sd.install.assert_not_called()
