"""Verify actual novel wrapping and ink positions without a USB screen."""
import pytest
from PIL import Image, ImageDraw
import reader as r
import reading_tools as rt

pytestmark = pytest.mark.skipif("微软雅黑" not in rt.FAMILIES, reason="YaHei fixture")


def ink(text, style, size=32):
    image = Image.new("L",(size*8,2*size))
    rt.draw_line(ImageDraw.Draw(image),(size,size//2),text,size,style,255)
    return image


@pytest.mark.parametrize("mark","“”‘’、，。！？：；")
@pytest.mark.parametrize("spacing",[0,1,3])
def test_ink_and_wrap_use_same_half_cell(mark,spacing):
    style = rt.Layout(enhanced=True,spacing=spacing)
    step = 32+spacing
    img = ink("鲁"+mark+"鲁",style)
    start = 32 + step
    stop = start + step//2
    # Keep the visible mark between its neighbors, even for right-bearing “.
    assert img.crop((start,0,stop,64)).getbbox()
    assert img.getbbox()[2] in (stop+32,stop+33)
    assert img.crop((0,0,start,64)).tobytes() == ink("鲁",style).crop((0,0,start,64)).tobytes()


@pytest.mark.parametrize("spacing",[0,1,2,3,4,5,6])
def test_extra_character_fits_and_long_cluster_can_continue(spacing):
    style=rt.Layout(enhanced=True,spacing=spacing)
    count=(r.text_box(32,style)[1]+spacing)//(32+spacing)
    line="风，雨、"+"山"*(count-3)
    assert r.break_line(line+"河",0,32,style)==(line,len(line))
    many="水"*(count-2)+"！"*7+"天晴了"
    row,end=r.break_line(many,0,32,style)
    assert row.endswith("！！！！") and many[end]=="！"
    assert r.break_line(many,end,32,style)[0]==many[end:]
    # A normal isolated comma still stays with the preceding CJK letter.
    row,end=r.break_line("水"*count+"，天晴了",0,32,style)
    assert row=="水"*(count-1)


@pytest.mark.parametrize("family",list(rt.FAMILIES))
def test_compact_cells_preserve_ink(family):
    for size in r.FONT_SIZES:
        for bold in (False,True):
            style=rt.Layout(enhanced=True,family=family,bold=bold,spacing=1)
            for mark in "“”‘’、，。！？：；（）":
                face=rt.font(size,family)
                before=Image.new("L",(size*8,2*size))
                ImageDraw.Draw(before).text((size,size//2+rt._baseline(size,family)),mark,
                    font=face,fill=255,stroke_width=int(bold),anchor="ls")
                after=ink(mark,style,size)
                assert before.crop(before.getbbox()).tobytes()==after.crop(after.getbbox()).tobytes()
                x0,_,x1,_=after.getbbox()
                assert size <= x0 < x1 <= size+size*.75


def test_ellipsis_dash_and_latin_keep_their_original_width():
    for c in "…—a,.!":
        assert rt.advance(32,"微软雅黑",c)==rt.font(32,"微软雅黑").getlength(c)
