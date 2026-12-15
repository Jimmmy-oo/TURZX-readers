import io
import math
import time
from unittest.mock import Mock
import pytest
import ai_status as ai
import lx_lyrics as lx
from audio_fft import N, BANDS, spectrum, plan
from music_panel import render_music
import reader


def test_lx_stream_and_seek():
    data = io.BytesIO(b'event: name\ndata: "Song"\n\nevent: progress\ndata: 12.3\n\n')
    stream = lx.events(data)
    assert next(stream) == ("name","Song")
    assert next(stream) == ("progress",12.3)
    with pytest.raises(EOFError):
        next(stream)
    t = lx.Track()
    for key,val in [('status','playing'),('name','A'),('duration',100),
                    ('lyric','[00:00]旧'),('lxlyric','[00:00]<0,4000>新\n[00:04]下一句')]:
        t.update(key,val)
    t.update('progress',5)
    assert t.view()[-1][0] == '下一句'
    t.update('progress',2)
    assert t.view()[-1] == ('新','下一句',.5)
    t.update('name','B')
    assert not t.view()[-1]


def test_subscription_one_connection(monkeypatch):
    stream = io.BytesIO(b'event: status\ndata: "playing"\n\nevent: progress\ndata: 1\n\nevent: progress\ndata: 2\n\n')
    stream.status = 200
    conn = Mock()
    conn.getresponse.return_value = stream
    monkeypatch.setattr(lx,'HTTPConnection',Mock(return_value=conn))
    l = lx.Lyrics()
    l.enabled = True
    l.stop.wait = lambda delay: l.stop.set()
    l.subscribe()
    conn.request.assert_called_once()
    assert conn.request.call_args.args[1].startswith("/subscribe-player-status?")
    assert l.track is None


def test_spectrum_silence_and_pitch():
    assert spectrum([0]*N,48000) == [0]*BANDS
    for k in (9,43,346):
        values = spectrum([math.sin(2*math.pi*i*k/N)*.5 for i in range(N)],48000)
        i = values.index(max(values))
        edges = plan(48000)[-1]
        assert edges[i] <= k < edges[i+1]


def test_screen_and_return():
    # Exercise the real mode and frame logic without creating another Tcl interpreter.
    app=reader.Reader.__new__(reader.Reader)
    app.root=Mock()
    app.root.state.return_value="withdrawn"
    app.path="demo.txt"
    app.chapter_key=("demo.txt",)
    app.screen_mode="fullscreen"
    app.music=False
    app.reconnect_job=None
    app.hotkey_error=""
    app.start_hotkeys=app.save_progress=app.queue_frame=Mock()
    app.link_button=app.note=Mock()
    app.lines=[]
    app.size=Mock()
    app.size.get.return_value=32
    app.palette=app.side=app.flip=app.theme_flip=Mock()
    app.fullscreen_lyrics=app.reading_lyrics=Mock()
    app.delta=Mock()
    app.delta.get.return_value=""
    app.theme_source=Mock(return_value=None)
    app.watch=ai.Watch()
    for full in (True,False):
        app.select_screen_mode(full)
        app.select_screen_mode(True,music=True)
        assert app.frame.source == ('music',None)
        assert app.music and app.fullscreen
        app.switch_theme()
        assert not app.music and app.fullscreen==full
        assert app.frame.source == (('builtin',None) if full else None)


def test_ai_no_startup_spam_and_expiry(monkeypatch):
    w=ai.Watch()
    records={"x":("running",time.time())}
    w.sources={"WorkBuddy":lambda:records.copy()}
    assert w.scan()==""
    records["x"]=("submitted",time.time())
    assert "待复核" in w.scan()
    w.end=0
    assert w.scan()==""
    records["x"]=("blocked",time.time()-7200)
    assert w.scan()==""
    w.sources={"Codex":lambda: (_ for _ in ()).throw(OSError())}
    assert w.scan()=="" and "不可用" in w.summary


def test_music_frame():
    im=render_music(('', '', '', 0,0,None),None)
    assert im.size==(1920,480)
    assert len(reader.encode_live_frame(im,True)) < 524288


def test_codex_metadata(tmp_path,monkeypatch):
    monkeypatch.setattr(ai,'HOME',tmp_path)
    f=tmp_path/'.codex/sessions/demo.jsonl'
    f.parent.mkdir(parents=True)
    monkeypatch.setattr(ai,'rows',lambda *a:[(str(f),)])
    cache={}
    for kind in ('task_started','task_complete'):
        with f.open('a') as out:
            out.write('{"timestamp":"2026-12-14T11:09:44.266Z","ordinal":1,"type":"event_msg","payload":{"type":"'+kind+'"}}\n')
        assert ai.codex(cache)[str(f)][0]==kind



@pytest.mark.parametrize("rate", [8000,44100,48000,96000])
def test_real_fft_matches_direct_dft(rate):
    samples = [.013*math.sin(.79*i)+.003*math.cos(.11*i) for i in range(N)]
    edges = plan(rate)[-1]
    measured = spectrum(samples,rate)
    windowed = [x*(.5-.5*math.cos(2*math.pi*i/N)) for i,x in enumerate(samples)]
    for band in (0, 7, 21, 32, 47):
        peak = 0
        for k in range(edges[band],edges[band+1]):
            step = -2*math.pi*k/N
            peak = max(peak,abs(sum(x*complex(math.cos(i*step),math.sin(i*step))
                                    for i,x in enumerate(windowed))))
        expected = max(0.,min(1.,(20*math.log10(peak*4/N+1e-8)+72)/72))
        assert measured[band] == pytest.approx(expected,abs=1e-9)


def test_music_cache_invalidates_on_song_and_progress():
    from music_panel import track_header
    track_header.cache_clear()
    def render(song, t):
        return render_music(("playing",song,"歌手",t,190,("歌词","下一句",t)),[.2]*48)
    one = render("一",0)
    two = render("一",1)
    assert track_header.cache_info().hits == 1
    assert one.tobytes() != two.tobytes()
    assert two.tobytes() != render("二",1).tobytes()
    assert track_header.cache_info().currsize == 1


def test_music_can_recover_once_from_stalled_encoder(monkeypatch):
    app = reader.Reader.__new__(reader.Reader)
    app.sensors = None
    app.full_player = Mock(key=None)
    app.music_active = True
    app.backend = "x264"
    app.encoder_fallback = False
    app.economical=False
    app.low_priority_render = lambda:False
    app.full_player.lyrics.music.return_value=(("playing","test","",0,30,None),None)
    app.video = Mock()
    app.video.encoder.flip = True
    app.video.encoder.backend = "x264"
    app.video.reserve.side_effect = OSError("stalled")
    app.video_failed = False
    app.retry_video_at = 0.
    app.pending = None
    app.closing = False
    frame = Mock(source=("music",None), flip=True, preview=False, notice="")
    fresh = Mock(fps=32.)
    fresh.encoder.flip = True
    fresh.encoder.backend = "x264"
    factory = Mock(return_value=fresh)
    monkeypatch.setattr(reader.live_video,"Video",factory)
    for name in ("render_music","display_image","encode_live_frame"):
        monkeypatch.setattr(reader,name,Mock())
    tick = [10]
    monkeypatch.setattr(reader,"time",Mock(monotonic=lambda:tick[0]))
    assert "重试" in app.send_current_frame(frame).status
    app.send_current_frame(frame)
    factory.assert_not_called()
    tick[0] += 4
    assert "H.264" in app.send_current_frame(frame).status
    factory.assert_called_once()
    assert app.video is fresh and not app.video_failed
    fresh.reserve.side_effect=OSError("stalled")
    assert "PNG" in app.send_current_frame(frame).status
    tick[0] += 100
    app.send_current_frame(frame)
    factory.assert_called_once()
    app.stop_audio()
    assert not app.video_failed and not app.retry_video_at
