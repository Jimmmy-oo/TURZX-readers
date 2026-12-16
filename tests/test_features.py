import base64
import io
import threading
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile
from PIL import Image
import pytest
import ai_status, book_cache, chapters, lx_lyrics, music_panel, reader, sd_theme


def fixture(path, ref="part%202.xhtml"):
    with ZipFile(path,"w") as z:
        z.writestr("META-INF/container.xml",'<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>')
        z.writestr("OPS/book.opf",f'''<package xmlns="http://www.idpf.org/2007/opf">
        <manifest><item id="b" href="{ref}" media-type="application/xhtml+xml"/>
        <item id="a" href="first.xhtml" media-type="application/xhtml+xml"/>
        <item id="nav" properties="nav" href="nav.xhtml" media-type="application/xhtml+xml"/></manifest>
        <spine><itemref idref="a"/><itemref idref="b"/></spine></package>''')
        z.writestr("OPS/nav.xhtml",'<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><a href="part%202.xhtml">晨光</a></nav></body></html>')
        z.writestr("OPS/first.xhtml","<html><head><title>ignore</title></head><body><h1>第1章 雨</h1><script>bad</script><p>河水漫过石桥。</p></body></html>")
        z.writestr("OPS/part 2.xhtml","<p>朝霞映红水面。</p>"*30)


def test_epub_order_and_progress(tmp_path):
    path=tmp_path/"demo.epub"
    fixture(path)
    target=book_cache.epub(tmp_path,path,(1,2))
    data=target.read_text(encoding="utf8")
    assert data.startswith("第1章 雨\n河水漫过石桥。")
    assert "bad" not in data and "ignore" not in data and "第2章 晨光" in data
    assert target==book_cache.epub(tmp_path,path,(1,2))
    assert book_cache.epub(tmp_path,path,(1,3))!=target
    stop=threading.Event()
    scanner=Mock(side_effect=chapters.scan)
    args=tmp_path,path,target,"utf-8",(1,2),stop,scanner
    result=book_cache.chapter_index(*args)
    assert [c.number for c in result]==[1,2]
    assert book_cache.chapter_index(*args)==result and scanner.call_count==1
    assert reader.read_lines(target,"utf-8",result[1].offset,32,4)[0][0]=="第2章 晨光"
    next(tmp_path.glob("*.json")).write_text("{",encoding="utf8")
    assert book_cache.chapter_index(*args)==result and scanner.call_count==2


def test_invalid_epub(tmp_path):
    path=tmp_path/"demo.epub"
    path.write_bytes(b"invalid")
    with pytest.raises(ValueError):book_cache.epub(tmp_path,path,(1,2))
    fixture(path,"../../escape.xhtml")
    with pytest.raises(ValueError):book_cache.epub(tmp_path,path,(1,2))
    assert not list(tmp_path.glob("*.txt"))


def test_translation_and_seek():
    track=lx_lyrics.Track()
    track.update("name","One")
    track.update("lyric","[00:01]First\n[00:03]Second\n[00:08]Third")
    track.update("tlyric","[00:01.01]甲\n[00:03]乙")
    assert track.details(3.12)[2:4]==("乙","First")
    assert 0<track.details(3.12)[4]<1
    assert track.details(8)[2]==""
    assert track.details(1.05)[2]=="甲"
    track.update("name","Two")
    assert not track.translation and not track.cover


def test_album_color_and_rotation():
    def pic(color):
        src=Image.new("RGB",(100,100),color)
        src.paste("white",(10,40,30,65))
        f=io.BytesIO()
        src.save(f,"PNG")
        return "data:image/png;base64,"+base64.b64encode(f.getvalue()).decode()
    blue,red=pic("#1844ea"),pic("#fb2030")
    assert music_panel.artwork(blue)[-1]!=music_panel.artwork(red)[-1]
    def frame(pos):
        im=music_panel.render_music(("playing","Title","Artist",pos,200,("One","Two",.2)),(blue,"","一","",1))
        return im.crop((140,140,345,340)).tobytes()
    assert frame(1)!=frame(2)
    assert music_panel.artwork("data:image/jpg;base64,???")[0].size==(224,224)


def test_idle_display_sends_once(monkeypatch):
    send=Mock()
    monkeypatch.setattr(reader,"display_image",send)
    app=reader.Reader.__new__(reader.Reader)
    app.static_key=None
    render=Mock(return_value=Image.new("RGB",(1920,480)))
    frame=Mock(preview=False,flip=True)
    for key in ("A","A","B"):app.static_display(key,render,frame)
    assert send.call_count==render.call_count==2


def test_overlay_dedup_and_retry(monkeypatch):
    sent=Mock()
    monkeypatch.setattr(sd_theme,"display_image",sent)
    p=sd_theme.Player()
    p.update_overlay(1,lambda:b"same")
    p.update_overlay(2,lambda:b"same")
    assert sent.call_count==1
    p.suspend()
    p.update_overlay(3,lambda:b"same")
    assert sent.call_count==2
    sent.side_effect=OSError("no ACK")
    with pytest.raises(OSError):p.update_overlay(4,lambda:b"new")
    assert p.overlay_key==3


def test_only_selected_ai_sources():
    assert set(ai_status.Watch().sources)=={"Codex","agy"}


def test_resume_events_coalesce():
    app=reader.Reader.__new__(reader.Reader)
    app.root=Mock()
    app.closing=False
    app.autosend=True
    app.resume_job=app.reconnect_job=None
    app.schedule_resume()
    app.schedule_resume()
    app.root.after_cancel.assert_called_once()
    app.retry_sd=Mock()
    app.resume_display()
    app.retry_sd.assert_called_once()


@pytest.mark.parametrize("full",[True,False])
def test_header_selection_exclusive_and_both_off(full):
    class Flag:
        def __init__(self,v):self.v=v
        def get(self):return self.v
        def set(self,v):self.v=v
    app=reader.Reader.__new__(reader.Reader)
    app.save_progress=Mock()
    app.compose=Mock()
    app.fullscreen=full
    app.music=app.dashboard=False
    app.reading_lyrics,app.reading_ai=Flag(True),Flag(False)
    app.fullscreen_lyrics,app.fullscreen_ai=Flag(True),Flag(False)
    a,b=(app.fullscreen_lyrics,app.fullscreen_ai) if full else (app.reading_lyrics,app.reading_ai)
    b.set(True)
    app.change_header(full,True)
    assert app.ai_visible() and not a.get()
    a.set(True)
    app.change_header(full,False)
    assert a.get() and not app.ai_visible()
    a.set(False)
    app.change_header(full,False)
    assert not a.get() and not b.get()
    assert (app.reading_lyrics if full else app.fullscreen_lyrics).get()


def test_ai_does_not_poll_lx_or_change_monitor_rate():
    player=Mock(stream=Mock(spec=sd_theme.PacedStream))
    player.present.return_value=("native",500)
    ui=reader.FullscreenTheme(None,player,None,None)
    key=("builtin",None)
    ui.key,ui.asset=(key,True),"mock"
    ui.lyrics.current=Mock()
    pair=ai_status.Watch().compact()
    assert ui.present(key,True,None,0,ai_pair=pair).interval==1000
    assert ui.caption==pair
    ui.lyrics.current.assert_not_called()



def test_long_codex_session_metadata(tmp_path,monkeypatch):
    monkeypatch.setattr(ai_status,"HOME",tmp_path)
    file=tmp_path/".codex/sessions/long.jsonl"
    file.parent.mkdir(parents=True)
    monkeypatch.setattr(ai_status,"rows",lambda *a:[(str(file),)])
    event='{"timestamp":"2026-12-15T02:10:00Z","type":"event_msg","payload":{"type":"task_started"}}'
    file.write_bytes(event.encode()+b"\n"+b"."*1800000)
    cache={}
    assert ai_status.codex(cache)[str(file)][0]=="task_started"
    with file.open("ab") as h:
        h.write(b"\n"+event.replace("task_started","task_complete").encode())
    assert ai_status.codex(cache)[str(file)][0]=="task_complete"


def test_seek_skips_animation():
    track=lx_lyrics.Track()
    track.update("lyric","[00:00]一"+chr(10)+"[00:09]二")
    track.update("progress",9.05)
    assert len(track.lines)==2 and track.details(9.05)[4]==1


def test_non_overlapping_lyric_lanes(monkeypatch):
    boxes=[]
    def bounds(im,text,y,size,*args,**kw):
        if text:boxes.append((y-size//2-8,y+size//2+8))
    monkeypatch.setattr(music_panel,"line",bounds)
    for step in range(11):
        for trans in ("","译文"):
            boxes.clear()
            music_panel.render_music(("playing","song","artist",1,30,("active","next",2)),
                                     ("","",trans,"previous",step/10))
            assert all(0<=a<b<=480 for a,b in boxes)
            assert all(one[1]<two[0] for one,two in zip(boxes,boxes[1:]))


def test_codex_live_file_with_stale_windows_timestamp(tmp_path,monkeypatch):
    import os,sqlite3,time
    from datetime import datetime,timezone
    monkeypatch.setattr(ai_status,"HOME",tmp_path)
    root=tmp_path/".codex"
    folder=root/"sessions"
    folder.mkdir(parents=True)
    now=int(time.time())
    def event(kind):
        ts=datetime.now(timezone.utc).isoformat()
        return ('{"timestamp":"'+ts+'","ordinal":7,"type":"event_msg","payload":{"type":"'+kind+'"}}\n').encode()
    db=sqlite3.connect(root/"state_5.sqlite")
    try:
        db.execute("create table threads(rollout_path text, archived int, thread_source text, updated_at int)")
        for name in ("fresh","open","archived","internal"):
            path=folder/(name+".jsonl")
            path.write_bytes(event("task_started"))
            if name=="open":
                with path.open("ab") as out:
                    out.write(b"."*2500000+b"\n")
                os.utime(path,(now-3900,now-3900))
            db.execute("insert into threads values(?,?,?,?)",(str(path),int(name=="archived"),
                       "guardian_review" if name=="internal" else "user",now))
        db.commit()
    finally:
        db.close()
    watch=ai_status.Watch()
    watch.sources={"Codex":watch.sources["Codex"]}
    watch.scan()
    assert watch.compact()[0]=="Codex  执行中 ×2"
    target=folder/"open.jsonl"
    with target.open("ab") as out:
        out.write(event("task_complete"))
    os.utime(target,(now-3900,now-3900))
    watch.scan()
    assert watch.compact()[0]=="Codex  执行中 ×1"
    assert {s for s,t in dict(watch.snapshot)["Codex"]}=={"task_started","task_complete"}
