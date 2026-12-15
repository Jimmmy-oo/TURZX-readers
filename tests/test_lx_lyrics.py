from PIL import Image, ImageChops
import lx_lyrics as lx
import theme_panel as panel
from fullscreen_theme import FullscreenTheme
from unittest.mock import Mock


def test_timing_and_seek():
    rows = lx.parse("[00:01.000]<0,500>你<600,400>好\n[00:03.00]下一句")
    assert lx.caption(rows, .5, 6) is None
    assert lx.caption(rows, 1.25, 6) == ("你好", "下一句", .5)
    assert lx.caption(rows, 1.55, 6)[2] == 1
    assert lx.caption(rows, 4, 6) == ("下一句", "", 1)
    assert lx.caption(rows, 1.8, 6)[2] == 1.5


def test_offset_repeat_and_gap():
    rows = lx.parse("[offset:100]\n[00:01.10][00:04.10]星光\n[00:03.10]")
    assert lx.caption(rows, 2, 6) == ("星光", "星光", 1)
    assert lx.caption(rows, 3.5, 6) is None
    assert lx.caption([], 9, 20) is None


def test_headers_only():
    def image(lyrics, width=1920):
        im = Image.new("RGBA", (width, 480))
        panel.draw_dial(im, 0, width, frame=None, background=False, lyrics=lyrics)
        return im
    line = ("风" * 42, "云" * 36, 15.5)
    original = image(None)
    modified = image(line)
    for box in [(0, 105, 1920, 480), (640, 0, 1300, 105), (1800, 0, 1920, 105)]:
        assert original.crop(box).tobytes() == modified.crop(box).tobytes()
    assert image(None, 1280).tobytes() != image(line, 1280).tobytes()
    assert ImageChops.difference(modified.convert("RGB"), image((*line[:2], 17)).convert("RGB")).getbbox()


def test_overlay_cache():
    player = Mock()
    player.present.return_value = ("SD", 1000)
    ui = FullscreenTheme(None, player, None, None)
    key = ("builtin", None)
    ui.key = key, True
    ui.asset = "mock"
    ui.lyrics.current = Mock(side_effect=[("听见", "回声", .2), ("听见", "回声", .9)])
    def frame(enabled):
        output = ui.present(key, True, None, 0, lyrics=enabled)
        return output.interval, player.present.call_args.args[1]
    first, second = frame(True), frame(True)
    assert first[0] == 125 and first[1] != second[1]
    assert frame(False) == (1000, (None, None, ""))


def test_pause_and_disconnect(monkeypatch):
    lyrics = lx.Lyrics()
    track = lx.Track()
    track.update("lyric", "[00:00]星光")
    track.update("duration", 4)
    track.update("status", "playing")
    track.update("progress", 1)
    lyrics.worker = Mock()
    lyrics.track = track
    assert lyrics.current()[0] == "星光"
    track.update("status", "paused")
    assert lyrics.current() is None
    lyrics.disable()
    assert lyrics.track is None


def test_reading_lyrics_stay_inside_headers():
    import reader
    for side, origin in (("左侧", 640), ("右侧", 0)):
        def frame(caption):
            return reader.render(("阅读测试",), 32, "黑色", side, theme_frame=None,
                                 overlay=True, lyrics=caption)
        plain = frame(None)
        current = frame(("星" * 40, "光" * 40, 7.5))
        later = frame(("星" * 40, "光" * 40, 12))
        left = (origin+16, 17, origin+375, 80)
        right = (origin+905, 17, origin+1264, 80)
        assert current.crop(left).tobytes() != later.crop(left).tobytes()
        assert current.crop(right).tobytes() == later.crop(right).tobytes()
        assert current.crop(right).tobytes() != plain.crop(right).tobytes()
        for x in (origin+16, origin+948):
            bounds = current.crop((x, 0, x+316, 100)).getbbox()
            assert abs((bounds[1]+bounds[3])/2 - 60) <= 2
        for box in (left, right):
            current.paste(plain.crop(box), box)
        assert current.tobytes() == plain.tobytes()


def test_independent_lyrics_menu_and_restart(tmp_path, monkeypatch):
    import reader
    import json
    monkeypatch.setattr(reader, "STATE", tmp_path / "settings.json")
    monkeypatch.setattr(reader, "DesktopControls", Mock())
    monkeypatch.setattr(reader, "catalog", lambda directory: {})

    def start():
        root = reader.tk.Tk()
        root.withdraw()
        app = reader.Reader(root)
        app.path = "test.txt"
        app.autosend = True
        app.queue_frame = Mock()
        return app

    for legacy in (False, True):
        reader.STATE.write_text(json.dumps({"_preferences": {"lyrics": legacy}}))
        app = start()
        try:
            assert app.reading_lyrics.get() == app.fullscreen_lyrics.get() == legacy
            from desktop_ui import Painter
            def select_header(full,lyrics):
                app.ui.p=Painter()
                app.ui.targets=[]
                app.ui.header(482,full)
                app.ui.targets[int(lyrics)][-1]()
            for mode in (False,True):
                app.fullscreen=mode
                app.compose()
                assert app.frame.lyrics==legacy
                select_header(mode,not legacy)
                assert app.frame.lyrics!=legacy
            select_header(False,legacy)
            assert app.frame.lyrics!=legacy
        finally:
            app.close()
        app = start()
        try:
            assert app.reading_lyrics.get() == legacy
            assert app.fullscreen_lyrics.get() != legacy
        finally:
            app.close()


def test_fullscreen_one_second_does_not_slow_lyrics_or_legacy_video():
    import sd_theme
    player = Mock(stream=Mock(spec=sd_theme.PacedStream))
    player.present.return_value = ("native",500)
    ui = FullscreenTheme(None,player,None,None)
    key = ("builtin",None)
    ui.key, ui.asset = (key,True), "mock"
    assert ui.present(key,True,None,0).interval == 1000
    ui.lyrics.current = Mock(return_value=("第一行","下一行",.35))
    assert ui.present(key,True,None,0,lyrics=True).interval == 125
    player.stream = Mock(spec=sd_theme.VideoStream)
    player.present.return_value = ("usb",250)
    assert ui.present(key,True,None,0).interval == 250


def test_complete_fullscreen_snapshot_once_per_second(monkeypatch):
    import telemetry
    import full_telemetry
    now = [5.]
    monkeypatch.setattr(telemetry,"monotonic",lambda:now[0])
    volume, disks = Mock(side_effect=[33,42]), Mock(side_effect=[10,20,30,40])
    monkeypatch.setattr(full_telemetry,"audio_volume",volume)
    monkeypatch.setattr(full_telemetry,"disk_percent",disks)
    s = telemetry.Sensors.__new__(telemetry.Sensors)
    s.due = s.slow_gpu_due = 0.
    s.last_full = False
    s.memory = Mock(return_value=0)
    s.cpu = Mock()
    s.gpu = 1
    s.gpu_name = "test"
    s.temp = Mock(return_value=0)
    s.vram = s.util = Mock(return_value=1)
    s.clock = s.watts = None
    s.full_monitor = None
    first = s.sample(full=True)
    now[0] += .875
    assert s.sample(full=True) is first
    now[0] += .125
    second = s.sample(full=True)
    assert first.extra.disk_c == 10 and second.extra.disk_c == 30
    assert first.extra.volume == 33 and second.extra.volume == 42
    assert s.cpu.sample.call_count == s.temp.call_count == 2
    now[0] += .1
    s.sample(full=False)
    assert s.temp.call_count == volume.call_count == 2
