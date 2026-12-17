"""Reader text layout: no USB connection or real book needed."""
import pytest
from PIL import Image, ImageDraw, ImageChops
import reading_tools as rt
import reader as r

pytestmark = pytest.mark.skipif("微软雅黑" not in rt.FAMILIES, reason="YaHei fixtures")

def wrapped(text, size=32, style=rt.Layout(enhanced=True)):
    pos = 0
    rows = []
    while pos < len(text):
        line, end = r.break_line(text,pos,size,style)
        assert end > pos
        rows.append(line)
        pos = end
    return rows


def test_end_quote_and_no_extra_row():
    # 55 code points at 18 ideographs per row.
    text = "　　“" + "犼"*50 + "。”"
    rows = wrapped(text)
    assert len(rows) == 3 and rows[-1].endswith("犼。”")
    assert "".join(rows) == text
    for ch in "”’":
        rows = wrapped("雪"*18+ch)
        assert rows[-1] == "雪"+ch
    for ch in "“‘":
        assert wrapped("山"*17+ch+"雨")[-1] == ch+"雨"


def test_regular_text_loads_no_fallback():
    rt.glyph.cache_clear()
    rt._backup.cache_clear()
    r.reading_page.cache_clear()
    assert rt.DEFAULT.family == "微软雅黑"
    r.reading_page(("“犼、筮、鸷，江畔月明。”",),32,"黑色")
    assert rt._backup.cache_info().misses == 0
    assert rt._backup.cache_info().maxsize <= 2
    assert rt.glyph.cache_info().maxsize <= 2048


@pytest.mark.parametrize("char,filename", [("𠮷","simsunb.ttf"),("𰻞","SimsunExtG.ttf"),
    ("아","malgun.ttf"),("∀","seguisym.ttf"),("ᴗ","segoeui.ttf")])
def test_real_fallback_and_shared_measurement(char,filename):
    if not (rt.FONTS/filename).is_file():
        pytest.skip(filename)
    family=rt.DEFAULT.family
    main=rt.font(32,family)
    if rt._supported(main,char,main.getlength(char)):
        pytest.skip("main font already covers test character")
    name,width=rt.glyph(32,family,char)
    assert name and rt._supported(rt._backup(32,name),char,width)
    assert width == rt._backup(32,name).getlength(char)
    assert rt.advance(32,family,char) == width
    txt="甲"+char+"乙"
    actual=Image.new("L",(150,72))
    rt.draw_line(ImageDraw.Draw(actual),(12,8),txt,32,rt.DEFAULT,255)
    expected=Image.new("L",actual.size)
    d=ImageDraw.Draw(expected)
    x=12
    for c,font in zip(txt,(main,rt._backup(32,name),main)):
        d.text((x,8+rt._baseline(32,family)),c,font=font,fill=255,anchor="ls")
        x+=font.getlength(c)
    assert ImageChops.difference(actual,expected).getbbox() is None


def test_unknown_private_symbols_are_not_replaced_by_icons(monkeypatch):
    assert rt._candidates("\ue0a4") == ()
    rt.glyph.cache_clear()
    with monkeypatch.context() as m:
        m.setattr(rt,"_backup",lambda *args:None)
        assert rt.glyph(32,rt.DEFAULT.family,"𠮷")[0] is None
    rt.glyph.cache_clear()


@pytest.mark.parametrize('size',r.FONT_SIZES)
def test_grid_not_shifted_after_quotes(size):
    for spacing in (0,3):
        style=rt.Layout(enhanced=True,spacing=spacing)
        image=Image.new("L",(size*4,100))
        rt.draw_line(ImageDraw.Draw(image),(0,10),"甲。”乙",size,style,255)
        reference=Image.new("L",image.size)
        rt.draw_line(ImageDraw.Draw(reference),(0,10),"甲甲乙",size,style,255)
        x=2*(size+spacing)
        assert image.crop((x,0,x+size,100)).tobytes()==reference.crop((x,0,x+size,100)).tobytes()
        assert image.crop((x,0,x+size,100)).getbbox()
    rows=wrapped("山"*40+"。”"+ "江"*15,size)
    assert all(not row.startswith(("。","”")) for row in rows)


@pytest.mark.parametrize('smart',[False,True])
def test_resume_after_fallback_and_quotes(tmp_path,smart):
    p=tmp_path/"book.txt"
    text=("　　“"+"雨"*50+"。”\n　　“𠮷아♩，犼鸷。”\n")*5
    p.write_text(text,encoding="utf8")
    style=rt.Layout(smart=smart)
    lines,offsets=r.read_lines(p,'utf8',0,32,120,style)
    assert "".join(lines)==text.replace("\n","")
    assert not any(line=="”" for line in lines)
    for i,offset in enumerate(offsets):
        assert r.read_lines(p,"utf8",offset,32,1,style)[0] == [lines[i]]
