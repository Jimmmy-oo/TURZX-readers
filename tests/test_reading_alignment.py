import pytest
from PIL import Image, ImageChops, ImageDraw
import reader as r
import reading_tools as rt

pytestmark = pytest.mark.skipif("微软雅黑" not in rt.FAMILIES, reason="YaHei metrics")
STYLE = rt.Layout(enhanced=True,spacing=1)

def bounds(lines, soft=()):
    img = r.reading_page(tuple(lines), 32, "黑色", STYLE, **({"soft":soft} if soft else {}))
    diff = ImageChops.difference(img, Image.new(img.mode, img.size, img.getpixel((0,0))))
    return [diff.crop((0,24+i*48,640,72+i*48)).getbbox() for i in range(len(lines))]


def test_word_and_comma_fit_first_row():
    first = "　　" + "山"*11 + "身先士卒、"
    assert r.break_line(first+"天",0,32,STYLE) == (first,18)


def test_spaced_full_row_centered():
    left,_,right,_ = bounds(["鲁"*18])[0]
    assert min(left,640-right) >= 20 and abs(left-(640-right)) <= 2


def test_low_horizontal_base():
    img = Image.new("L",(100,50))
    rt.draw_line(ImageDraw.Draw(img),(0,8),"古巫祝",32,STYLE,255)
    bottoms = [img.crop((x,0,x+32,50)).getbbox()[3] for x in (0,33,66)]
    assert max(bottoms)-min(bottoms) <= 1


@pytest.mark.parametrize("clean", [True,False])
def test_only_soft_rows_expand(tmp_path, clean):
    path = tmp_path/"test.txt"
    row = "鲁"*17
    path.write_text(row+"山，海\n"+row,encoding="utf8")
    soft = []
    style = rt.Layout(enhanced=True,spacing=1,clean=clean)
    lines,offsets = r.read_lines(path,"utf8",0,32,3,style,soft=soft)
    assert lines == [row,"山，海",row] and soft == [True,False,False]
    b = bounds(lines,tuple(soft))
    assert abs(640-b[0][2]-b[0][0]) <= 2
    assert b[2][2] == bounds([row])[0][2] < b[0][2]-25
    for i,offset in enumerate(offsets):
        flags = []
        assert r.read_lines(path,"utf8",offset,32,1,style,soft=flags)[0] == [lines[i]]
        assert flags == [soft[i]]
