from dataclasses import replace
from unittest.mock import Mock
from types import SimpleNamespace as NS
import pytest
import sd_library as lib
import sd_theme as sd
import reader


NAME = "reader-vinyl-11223344556677.h264"


@pytest.fixture
def ctx(tmp_path,monkeypatch):
    cat = lib.Catalog(tmp_path)
    files = {NAME:1234,"old.h264":600}
    player = Mock(active=None)
    monkeypatch.setattr(sd,"ASSET_DIR",tmp_path/"defaults")
    monkeypatch.setattr(sd,"storage",lambda:(12000,2000,10000))
    monkeypatch.setattr(sd,"list_videos",lambda:("old.h264",))
    monkeypatch.setattr(sd,"remote_size",lambda p:files.get(p.removeprefix(sd.VIDEO_DIR),0))
    monkeypatch.setattr(sd,"playback_flag",lambda:0)
    monkeypatch.setattr(lib.usb,"panel_version",lambda:lib.FIRMWARE)
    monkeypatch.setattr(lib.usb,"interface_paths",lambda:["0088"])
    monkeypatch.setattr(lib.time,"sleep",lambda d:None)
    def request(cmd,arguments):
        assert cmd==42
        assert arguments==sd.path_arguments(sd.VIDEO_DIR+NAME)
        files.pop(NAME)
        return b"\x2a\xc8"
    monkeypatch.setattr(sd,"request",Mock(side_effect=request))
    cat.installed(NAME,1234)
    card=cat.scan(player)
    item=next(v for v in card.files if v.name==NAME)
    return NS(cat=cat,item=item,card=card,player=player,files=files)


def test_missing_from_directory_and_after_delete(ctx):
    c=ctx
    assert len(c.card.files)==2 and not c.item.listed
    assert lib.describe(c.item.name)=="导出唱片"
    c.cat.remove(c.card,c.item,c.player,lambda:False)
    assert [v.name for v in c.cat.scan(c.player).files]==["old.h264"]
    assert c.files=={"old.h264":600}
    c.player.suspend.assert_called_once()
    with pytest.raises(ValueError):
        c.cat.remove(c.card,c.item,c.player,lambda:False)
    sd.request.assert_called_once()


@pytest.mark.parametrize("bad",["../old.h264","dir/x.h264",r"a\b.h264","x.H264/","x:old.h264",
                                 "..h264","*.h264"," name.h264","x.h264\n","old.h264\x00","firmware.bin","x..h264"])
def test_path_guard(ctx,bad):
    v=lib.Video(bad,800,True,True)
    with pytest.raises(ValueError):
        ctx.cat.remove(replace(ctx.card,files=(v,)),v,ctx.player,lambda:False)
    sd.request.assert_not_called()


@pytest.mark.parametrize("problem",["firmware","multiple","stale","active","playing","capacity","empty","cancel","unlisted","forged"])
def test_revalidate(ctx,monkeypatch,problem):
    c=ctx
    if problem=="firmware":monkeypatch.setattr(lib.usb,"panel_version",lambda:"other")
    if problem=="multiple":monkeypatch.setattr(lib.usb,"interface_paths",lambda:["a","b"])
    if problem=="stale":c.files[NAME]=567
    if problem=="active":c.player.active=NAME
    if problem=="playing":monkeypatch.setattr(sd,"playback_flag",lambda:1)
    if problem=="capacity":monkeypatch.setattr(sd,"storage",lambda:(12000,1000,11000))
    if problem=="empty":monkeypatch.setattr(sd,"storage",lambda:(0,0,0))
    if problem=="unlisted":
        c.item=c.card.files[0]
        monkeypatch.setattr(sd,"list_videos",lambda:())
    if problem=="forged":c.item=replace(c.item,size=2000)
    with pytest.raises((OSError,ValueError)):
        c.cat.remove(c.card,c.item,c.player,lambda:problem=="cancel")
    sd.request.assert_not_called()


@pytest.mark.parametrize("removed",[True,False])
def test_ambiguous_ack_never_repeated(ctx,removed):
    def fail(*args,**kwargs):
        if removed:ctx.files.pop(NAME)
        raise OSError()
    sd.request.side_effect=fail
    def act():
        ctx.cat.remove(ctx.card,ctx.item,ctx.player,lambda:False)
    if removed:act()
    else:
        with pytest.raises(OSError):act()
    sd.request.assert_called_once()


def test_guard_confirmation_and_concurrent_export(ctx,monkeypatch):
    a=reader.Reader.__new__(reader.Reader)
    a.card_inventory=ctx.card
    a.closing=False
    a.root=Mock()
    a._ui=NS(view="library")
    a.card_job=Mock()
    a.start_card_work=Mock()
    ask=Mock(return_value=False)
    monkeypatch.setattr(reader.messagebox,"askyesno",ask)
    a.delete_card_video(ctx.item)
    ask.assert_not_called()
    a.card_job=None
    a.delete_card_video(ctx.item)
    assert ask.call_args.kwargs["default"]=="no"
    a.start_card_work.assert_not_called()
    ask.return_value=True
    a.delete_card_video(ctx.item)
    a.start_card_work.assert_called_once_with(ctx.item)


def test_hint_without_file_not_listed(ctx,tmp_path):
    ctx.files.pop(NAME)
    ctx.cat.installed("bad/dir.h264",1234)
    assert [v.name for v in lib.Catalog(tmp_path).scan(ctx.player).files]==["old.h264"]
    assert "bad/dir.h264" not in ctx.cat.hints()

def test_display_name_does_not_replace_device_name(ctx):
    name = "reader-theme-"+"a"*20+"-"+"2"*14+".h264"
    ctx.cat.installed(name,500,"测试主题 · 正向")
    ctx.files[name]=500
    video=next(v for v in ctx.cat.scan(ctx.player).files if v.name==name)
    assert video.title=="测试主题 · 正向"
    ctx.files[name]=50
    video=next(v for v in ctx.cat.scan(ctx.player).files if v.name==name)
    assert not video.complete and not video.removable
