"""Resident-mode resource lifetimes, with no USB traffic."""
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

from PIL import Image
import pytest

import reader
import sd_theme as sd
import theme_panel
from overlay_layers import Layers
from telemetry import Readings


@pytest.mark.parametrize("book", [None, (("第一行",),32,"黑色","左侧")])
@pytest.mark.parametrize("flip", [True, False])
def test_static_ai_has_no_lyric_band(book, flip):
    m = Readings(17,31,4,12,42,59,1,4,"RTX")
    layers = Layers()
    reference = Layers()
    fallback = Mock(side_effect=AssertionError("unexpected fallback"))
    for line, static in (("Codex 执行中",True),("已完成",True),("歌词",False),("歌词",True)):
        args = m, flip, (line,"agy 空闲",0), "", fallback, book, reader.reading_page
        actual = layers.encode(*args, static_caption=static)
        expected = reference.encode(*args)
        assert (layers.band is None) == static
        assert (layers.line is None) == static
        with Image.open(BytesIO(actual)) as a, Image.open(BytesIO(expected)) as b:
            assert a.tobytes() == b.tobytes()


def test_still_preview_does_not_keep_decoder(monkeypatch,tmp_path):
    asset = tmp_path/"loop.webp"
    red, blue = [Image.new("RGB",(1280,480),c) for c in ("red","blue")]
    red.save(asset,save_all=True,append_images=[blue],duration=100,lossless=True)
    monkeypatch.setattr(theme_panel,"ASSET",asset)
    theme_panel.clear_background()
    try:
        image=red.copy()
        for frame, expected in ((0,red),(1,blue),(0,red)):
            theme_panel.draw_dial(image,0,1280,frame=frame)
            assert image.getpixel((0,0)) == expected.getpixel((0,0))
            assert theme_panel.animation.cache_info().currsize == frame
            assert theme_panel.preview_art.cache_info().currsize == 1-frame
    finally:
        theme_panel.clear_background()


def test_cached_loop_releases_file_and_reports_worker_failure(tmp_path,monkeypatch):
    path = tmp_path/"loop.h264"
    path.write_bytes((sd.PacedStream.AUD+b"\x10")*4)
    monkeypatch.setattr(sd,"request",lambda *a,**kw:bytes(12))
    stream=sd.PacedStream(path,32)
    try:
        assert stream.cached and stream.file.closed
        stream.deliver=Mock(side_effect=RuntimeError("stalled"))
        stream.pump()
        stream.worker.join(2)
        assert not stream.worker.is_alive()
        assert stream.error.__traceback__ is None
        with pytest.raises(OSError,match="stalled"):
            stream.pump()
    finally:
        stream.close()
    assert stream.cached is stream.error is None


def test_empty_later_loop_stops(tmp_path,monkeypatch):
    path = tmp_path/"large.h264"
    path.write_bytes(sd.PacedStream.AUD + bytes(800*1024))
    monkeypatch.setattr(sd,"request",lambda *a,**kw:bytes(12))
    stream=sd.PacedStream(path,32)
    try:
        assert stream.cached is None and not stream.file.closed
        stream.units=Mock(side_effect=[(stream.AUD,)*4,(),()])
        stream.deliver=lambda *a:True
        stream.run()
        assert stream.total==4 and stream.units.call_count==2
        with pytest.raises(ValueError,match="空视频"):
            stream.pump()
    finally:
        stream.close()
    assert stream.file.closed


def test_unexpected_chapter_error_finishes_poll(monkeypatch):
    app=Mock(chapter_mode="auto",chapter_key=None)
    def fail(*a,**kw):
        raise RuntimeError("index error")
    monkeypatch.setattr(reader.book_cache,"chapter_index",fail)
    reader.Reader.start_chapter_scan(app,Path("dummy.txt"),"utf-8",())
    _,_,stop,results=app.root.after.call_args.args
    failure=results.get(timeout=3)
    assert isinstance(failure,RuntimeError) and failure.__traceback__ is None
    results.put(failure)
    reader.Reader.finish_chapter_scan(app,stop,results)
    assert not app.chapter_loading and app.root.after.call_count==1
