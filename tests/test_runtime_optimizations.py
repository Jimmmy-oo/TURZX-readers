"""Offline verification of resident optimizations, SD reuse and update checks."""
from hashlib import sha256
from io import BytesIO
import os
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import cache_policy as cache
import reader_update as updater
import sd_library as library
import sd_theme as sd


def test_sd_inventory_short_lived_and_explicit_refresh(tmp_path,monkeypatch):
    files=["reader-ocean-flip-1234567890abcd.h264"]
    probe=Mock(return_value=333)
    listing=Mock(return_value=files)
    size=Mock(return_value=(1000,400,600))
    monkeypatch.setattr(sd,"remote_size",probe)
    monkeypatch.setattr(sd,"storage",size)
    monkeypatch.setattr(sd,"list_videos",listing)
    monkeypatch.setattr(library.usb,"panel_version",lambda:library.FIRMWARE)
    monkeypatch.setattr(sd,"ASSET_DIR",tmp_path)
    player=SimpleNamespace(active=None)
    cat=library.Catalog(tmp_path)
    a=cat.browse(player,(),1)
    assert cat.browse(player,files,1) is a
    assert listing.call_count==probe.call_count==1
    b=cat.scan(player,epoch=1)
    assert b is not a and listing.call_count==2
    size.return_value=(1000,450,550)
    c=cat.browse(player,files,1)
    assert c is not b
    d=cat.browse(player,files,2)
    assert d is not c
    cat.expires=0
    assert cat.browse(player,files,2) is not d
    cat.installed(files[0],333)
    assert cat.snapshot is None
    size.return_value=(0,0,0)
    with pytest.raises(OSError):
        cat.browse(player,files,2)


def test_queue_feedback_changes_bursts_and_backoff():
    stream=sd.PacedStream.__new__(sd.PacedStream)
    stream.total=13
    stream.fps=32
    stream.check_interval=8
    stream.feedback(0,False)
    assert stream.group_limit==4 and stream.check_at==29
    stream.feedback(1,False)
    assert stream.check_interval==32
    stream.feedback(4,False)
    assert stream.group_limit==2 and stream.check_at==17
    assert stream.next_deadline(1,2,1)==1+2/32
    stream.feedback(1,True)
    assert stream.group_limit==2
    stream.feedback(0,False)
    assert stream.group_limit==4


def test_actual_cache_use_preserves_fingerprint(tmp_path):
    hot=tmp_path/('theme-'+'a'*20+'.h264')
    cold=tmp_path/('theme-'+'b'*20+'.h264')
    for f in [hot,cold]:
        f.write_bytes(b'video')
        os.utime(f,(time.time()-200000,)*2)
    stamp=hot.stat().st_mtime_ns
    cache.touch(hot)
    cache.trim(tmp_path,cache.THEME,5,set())
    assert hot.stat().st_mtime_ns==stamp and not cold.exists()
    assert (tmp_path/'.cache-usage').is_file()


def sample():
    tag='v100.1.0'
    name=f'TurzxReader-{tag[1:]}-windows-x64-Setup.exe'
    return {'tag_name':tag,'prerelease':False,'draft':False,'assets':[dict(
        name=name,browser_download_url=updater.BASE+tag+'/'+name,state='uploaded',
        size=4,digest='sha256:'+sha256(b'test').hexdigest())]}


@pytest.mark.parametrize('change',['draft','prerelease','bad_host','length','digest','duplicate','old'])
def test_update_policy(change):
    data=sample()
    a=data['assets'][0]
    if change in ('draft','prerelease'):
        data[change]=True
    elif change=='bad_host':
        a['browser_download_url']='https://invalid.example/fake'
    elif change=='length':
        a['size']=2**31
    elif change=='digest':
        a['digest']=None
    elif change=='duplicate':
        data['assets'].append(a)
    else:
        data['tag_name']='v0.1.0'
        assert updater.release(data) is None
        return
    with pytest.raises(ValueError):
        updater.release(data)


def test_reject_tampering(tmp_path,monkeypatch):
    monkeypatch.setattr(updater,'ROOT',tmp_path)
    info=updater.release(sample())
    for content in [b'evil',b'tes',b'test!']:
        monkeypatch.setattr(updater,'fetch',lambda url:BytesIO(content))
        with pytest.raises(ValueError):
            updater.download(info)
        assert not list(tmp_path.iterdir())
    monkeypatch.setattr(updater,'fetch',lambda url:BytesIO(b'test'))
    path,size,digest=updater.download(info)
    assert updater.checked(path,size,digest)
    path.write_bytes(b'evil')
    assert not updater.checked(path,size,digest)


def test_auto_disabled_and_daily_budget(monkeypatch):
    app=SimpleNamespace(update_job=None,last_checked=int(time.time()))
    monkeypatch.setattr(updater,"run",Mock())
    updater.check(app,automatic=True)
    updater.run.assert_not_called()
    app.last_checked-=86401
    updater.check(app,automatic=True)
    updater.run.assert_called_once()
