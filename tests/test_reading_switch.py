"""The classic and enhanced novel layouts must remain independently selectable."""
from dataclasses import replace

from PIL import Image, ImageChops
import pytest
import reader as r
import reading_tools as rt

pytestmark = pytest.mark.skipif("微软雅黑" not in rt.FAMILIES, reason="YaHei fixture")


def test_classic_is_default_and_keeps_full_width():
    style=rt.Layout.load({"spacing":1})
    for c in "“”、，。！？":
        assert rt.cell(32,style,c)[1:] == (33,0)
    assert style.enhanced is False
    assert rt.Layout.load({"enhanced":"false"})==rt.DEFAULT
    assert r.break_line("江"*20,0,32,style)[1]==17
    assert r.break_line("江"*20,0,32,replace(style,enhanced=True))[1]==18


def test_classic_does_not_stretch_or_reuse_enhanced_bitmap():
    style=rt.Layout(spacing=1)
    lines=("鲁"*16+"，",)
    def render(st,soft):
        return r.reading_page(lines,32,"黑色",st,soft=(soft,))
    old=render(style,False)
    new=render(replace(style,enhanced=True),True)
    again=render(style,True)
    bg=Image.new(old.mode,old.size,old.getpixel((0,0)))
    assert ImageChops.difference(old,bg).getbbox()[0]==27
    assert ImageChops.difference(new,old).getbbox()
    assert not ImageChops.difference(old,again).getbbox()
