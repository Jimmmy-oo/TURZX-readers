from unittest.mock import Mock
from types import SimpleNamespace
from concurrent.futures import Future
import json
import sqlite3
import pytest

import lx_lyrics as lx
import player_sessions as ps


def info(app="KwMusic.exe", **change):
    values=dict(app=app,title="海",artist="风",album="深蓝",playing=True,
                duration=120,position=4.2,age=.2,rate=1.)
    values.update(change)
    return SimpleNamespace(**values)


@pytest.mark.parametrize("exe,label", [
    ("KwMusic.exe","酷我音乐"),("Kuwo.KuwoMusic!app","酷我音乐"),
    ("cloudmusic.exe","网易云音乐"),("NetEase.CloudMusic!app","网易云音乐"),
    ("QQMusic.exe","QQ 音乐"),("kugou.exe","酷狗音乐"),
    ("lx-music-desktop.exe","洛雪音乐"),("SpotifyAB.SpotifyMusic","Spotify")])
def test_player_names(exe,label):
    assert ps.player_name(exe)==label


def test_legacy_window():
    assert ps.legacy_title("歌名 - 歌手 - 酷我音乐")==("歌名","歌手")
    assert ps.legacy_title("酷我音乐 - 歌名 - 歌手")==("歌名","歌手")
    assert ps.legacy_title("酷我音乐")==("","")


def test_time_and_status(monkeypatch):
    feed=ps.External()
    l=lx.Lyrics()
    monkeypatch.setattr(ps,"local_lrc",lambda *args:"[00:04.3]海")
    t=feed.update(info(),l,Mock())
    assert t.view()[5][0]=="海"
    t=feed.update(info(playing=False,position=6.,age=4),l,Mock())
    assert t.view()[3]==6 and t.status=="paused"
    t=feed.update(info(position=35,age=.5,rate=2),l,Mock())
    assert abs(t.view()[3]-36)<.2
    assert feed.update(None,l,Mock()) is None


def test_lyric_delay_affects_words_translation_not_audio(monkeypatch):
    t=lx.Track()
    t.update("name","test")
    t.update("lxlyric","[00:00.0]前\n[00:02.0]<0,1000>晚<1000,800>风\n[00:04.0]后")
    t.update("tlyric","[00:02.0]Evening")
    t.update("duration",20)
    t.update("status","paused")
    t.update("progress",2.4)
    l=lx.Lyrics()
    l.with_art=True
    l.track=t
    l.media_worker=l.worker=Mock()
    l.adjust(t.source,500)
    view,details=l.music()
    assert view[5][0]=="前" and not details[2]
    l.adjust(t.source,-1000)
    later,details=l.music()
    assert later[5]==("晚风","后",.9)
    assert details[2]=="Evening" and details[3]=="前"
    assert view[3:5]==later[3:5]==(2.4,20)
    l.adjust(t.source,0)
    assert l.music()[0][5][2]==.4
    t.update("status","playing")
    l.with_art=False
    l.adjust(t.source,500)
    assert l.current()[0]=="前"


def test_auto_switch_and_saved_offsets():
    l=lx.Lyrics()
    l.track=lx.Track()
    l.track.status="playing"
    l.external=lx.Track()
    l.external.source="酷我音乐"
    l.external.status="playing"
    assert l.source()=="洛雪音乐"
    l.adjust(l.source(),-100)
    l.track.status="paused"
    assert l.source()=="酷我音乐"
    l.adjust(l.source(),500)
    r=lx.Lyrics()
    r.configure({"lyric_delays_ms":l.offsets,"cloud_song_lyrics":True})
    assert r.offset("洛雪音乐")==-100 and r.offset("酷我音乐")==500
    assert r.offset("网易云音乐")==0 and r.cloud_enabled
    r.adjust("酷我音乐",12000)
    assert r.offset("酷我音乐")==10000
    r.adjust("酷我音乐",0)
    assert r.offset("酷我音乐")==0
    l.disable()
    assert l.selected() is None


def test_match_only_live_cloud_track(tmp_path):
    path=tmp_path/"a.db"
    with sqlite3.connect(path) as db:
        db.execute("create table historyTracks(playtime integer,id text,jsonStr text)")
        db.execute("insert into historyTracks values(10000,'4321',?)",(json.dumps(
            dict(name="海",artists=[dict(name="风")],duration=170000)),))
    db.close()
    monkey = pytest.MonkeyPatch()
    monkey.setattr(ps.time,"time",lambda:12.)
    try: assert ps.cloud_song("海","风",path)==("4321",170,10)
    finally: monkey.undo()
    assert ps.cloud_song("海","别人",path) is None
    assert ps.cloud_song("其它","风",path) is None
    assert ps.cloud_lyrics("12&more")==("","")


def test_local_wins_and_manual_anchor(tmp_path,monkeypatch):
    l=lx.Lyrics()
    l.folder=str(tmp_path)
    l.cloud_enabled=True
    (tmp_path/"风 - 海.lrc").write_bytes("[00:00]短句".encode("gb18030"))
    feed=ps.External()
    feed.fetch=Mock(side_effect=AssertionError("no HTTP"))
    monkeypatch.setattr(ps,"cloud_song",lambda *a:("123",120,ps.time.time()-3))
    row=info("cloudmusic.exe",duration=0,age=2e10)
    l.external=feed.update(row,l,Mock())
    assert l.external.estimated and abs(l.external.view()[3]-3)<.2
    assert l.external.view()[-1][0]=="短句"
    assert l.synchronize(l.external,65)
    assert not l.synchronize(l.external,200)
    assert abs(feed.update(row,l,Mock()).view()[3]-65)<.1
    assert not l.synchronize(lx.Track(),22)


def test_late_result_cannot_bleed_into_next_song(monkeypatch):
    l=lx.Lyrics()
    l.cloud_enabled=True
    monkeypatch.setattr(ps,"local_lrc",lambda *a:"")
    monkeypatch.setattr(ps,"cloud_song",lambda title,*a:("1" if title=="海" else "2",120,ps.time.time()-1))
    feed=ps.External()
    late,live=Future(),Future()
    feed.fetch=Mock(side_effect=[("1",late),("2",live)])
    a=info("cloudmusic.exe")
    b=info("cloudmusic.exe",title="水")
    feed.update(a,l,Mock())
    late.set_result(("[00:00]旧",""))
    assert feed.update(b,l,Mock()).lines==[]
    live.set_result(("[00:00]新",""))
    assert feed.update(b,l,Mock()).view()[5][0]=="新"
    l.cloud_enabled=False
    assert not feed.update(b,l,Mock()).lines


def test_absolute_cloud_word_timing_and_delay():
    text, translated = ps.lyric_fields({"yrc":{"lyric":
        '{"t":1}\n[22750,2000](22750,1000,0)天(23750,1000,0)蓝\n[24750,500](24750,500,0)海'},
        "lrc":{"lyric":"[00:23.24]普通"},"ytlrc":{"lyric":"[00:22.75]Sky"}})
    t=lx.Track()
    t.update("lyric",text)
    t.update("tlyric",translated)
    t.update("progress",24.25)
    assert t.view()[5]==("天蓝","海",1.5)
    assert t.view(.5)[5]==("天蓝","海",1.)
    assert t.details(24.25)[2]=="Sky"


def test_empty_success_retries_pc_format(monkeypatch):
    import http.client
    responses=[{"code":200,"lrc":{"lyric":""}},
               {"code":200,"lrc":{"lyric":"[00:01.00]新"}}]
    paths=[]
    class Fake:
        def __init__(self,host,timeout):assert host=="music.163.com"
        def request(self,method,path,headers):paths.append(path)
        def getresponse(self):return self
        def __enter__(self):return self
        def __exit__(self,*a):pass
        status=200
        def read(self,n):return json.dumps(responses.pop(0)).encode()
        def close(self):pass
    monkeypatch.setattr(http.client,"HTTPSConnection",Fake)
    assert ps.cloud_lyrics("123")[0]=="[00:01.00]新"
    assert len(paths)==2 and all("lv=-1" in s for s in paths)


def test_failed_fetch_not_cached_forever(monkeypatch):
    a=lx.Lyrics()
    a.cloud_enabled=True
    monkeypatch.setattr(ps,"local_lrc",lambda *args:"")
    monkeypatch.setattr(ps,"cloud_song",lambda *args:("1",120,ps.time.time()-1))
    feed=ps.External()
    f=Future()
    f.set_result(("",""))
    feed.fetch=Mock(return_value=("1",f))
    row=info("cloudmusic.exe")
    feed.update(row,a,Mock())
    feed.update(row,a,Mock())
    assert not feed.cloud_cache and feed.fetch.call_count==1
    feed.next_try=0.
    feed.update(row,a,Mock())
    assert feed.fetch.call_count==2

def test_missing_history_uses_unique_queue_only(tmp_path):
    q=tmp_path/"webdata"/"file"
    q.mkdir(parents=True)
    db=tmp_path/"Library"/"webdb.dat"
    rows=[dict(track=dict(id=123,name="海",artists=[dict(name="风")],duration=201000))]
    path=q/"playingList"
    path.write_text(json.dumps(dict(list=rows)))
    assert ps.cloud_song("海","风",db)==("123",201.,0.)
    assert ps.cloud_song("海","错",db) is None
    rows.append(dict(track=dict(rows[0]["track"],id=456)))
    path.write_text(json.dumps(dict(list=rows)))
    assert ps.cloud_song("海","风",db) is None
