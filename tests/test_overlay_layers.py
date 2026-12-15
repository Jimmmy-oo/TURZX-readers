import io
from dataclasses import replace
from unittest.mock import Mock

import pytest
from PIL import Image
import overlay_layers as layers
import reader
from telemetry import Readings

M = Readings(67,55,12,24,26,113,1,4,"RTX 2050")
L = ("这条长句会从第一个字逐步变色，直到最后一个字","下一句",6.35)
BOOK = (("冬天的海边。","窗外，天色渐暗。"),32,"黑色","右侧")


def unexpected():
    raise AssertionError("unexpected fallback")


@pytest.mark.parametrize("flip", [True,False])
@pytest.mark.parametrize("side", ["左侧","右侧"])
def test_reading_transitions(flip,side):
    cache = layers.Layers()
    for i,palette in enumerate(reader.PALETTES):
        book = ((str(i),"第一行","第二行🙂"), (26,32,36,44)[i],palette,side)
        for cap,notice in [(None,""),(L,""),((*L[:2],12.5),"Codex · 已完成"),(None,"")]:
            data=cache.encode(M,flip,cap,notice,unexpected,book,reader.reading_page)
            original=reader.render(*book,M,None,overlay=True,lyrics=cap,notice=notice)
            with Image.open(io.BytesIO(data)) as seen:
                assert seen.tobytes()==reader.wire_image(original,flip).tobytes()


def test_cached_parts_invalidate_independently():
    cache=layers.Layers()
    factory=Mock(side_effect=reader.reading_page)
    cache.encode(M,True,L,"",unexpected,BOOK,factory)
    page,body,line=cache.page,cache.body,cache.line
    cache.encode(M,True,(*L[:2],10),"",unexpected,BOOK,factory)
    assert cache.page is page and cache.body is body and cache.line is not line
    cache.encode(replace(M,cpu=25),True,L,"",unexpected,BOOK,factory)
    assert cache.page is page and cache.body is not body and factory.call_count==1
    body=cache.body
    cache.encode(replace(M,cpu=25),True,L,"",unexpected,(("换页",),*BOOK[1:]),factory)
    assert cache.body is body and factory.call_count==2
    cache.clear()
    assert cache.band is cache.body is cache.page is cache.line is None


def test_lyrics_flip_and_fullscreen_fallback():
    cache=layers.Layers()
    for flip in [True,False]:
        for cap in (L,("新歌","下一句",2),("新歌","",1)):
            data=cache.encode(M,flip,cap,"",unexpected)
            original=Image.new("RGBA",(1920,480))
            reader.theme_panel.draw_dial(original,0,1920,M,None,background=False,lyrics=cap)
            assert Image.open(io.BytesIO(data)).tobytes()==reader.wire_image(original,flip).tobytes()
    assert cache.encode(M,True,None,"",lambda:b"legacy")==b"legacy"
    assert cache.band is None


def test_fallback_on_oversize(monkeypatch):
    monkeypatch.setattr(layers,"join",lambda *a: bytes(524289))
    cache=layers.Layers()
    assert cache.encode(M,True,L,"",lambda:b"legacy")==b"legacy"
    assert cache.page_key is cache.dial_key is None


def test_visible_metrics_only():
    assert layers.reading_metrics(M,L)==layers.reading_metrics(replace(M,gpu_mhz=1500,gpu_name='new'),L)
    assert layers.reading_metrics(M,None)!=layers.reading_metrics(replace(M,gpu_name='new'),None)
