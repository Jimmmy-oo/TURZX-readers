from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from io import BytesIO

import pytest
import tkinter as tk
from PIL import Image
from dashboard_fields import Binding, FIELDS, KINDS, Snapshot, Widgets, sprite, display_value
from theme_editor import EXAMPLE,Editor
import theme_layout as layout
from fullscreen_theme import FullscreenTheme


def test_measurements():
    r = Snapshot(replace(EXAMPLE,core_temps=(None,50,60),ec_cpu=None))
    assert r.value("low")==50 and r.value("mean")==55
    assert r.value("core0") is None and r.value("core1")==50
    assert r.value("core3") is None and r.value("cpu_temp")==60
    assert r.value("vram")==30 and r.value("ram_free")==pytest.approx(4.4)
    assert r.value("upload_m")==43500/2**20
    assert r.value("disk_c")==63
    for key in FIELDS:
        result = r.value(key)
        assert result is None or isinstance(result,(float,int))


@pytest.mark.parametrize("kind", KINDS)
def test_rendering(kind):
    b=Binding("cpu_temp",1800,450,kind,unit="°F",threshold=132,hide_missing=True)
    assert display_value(b,60)==140
    assert not sprite(b,None).getbbox()
    assert sprite(b,60,[10,20,None,60]).getbbox()
    assert (255,100,89,255) in [c for n,c in sprite(b,60).getcolors(100000)]
    assert sprite(b,50).tobytes()!=sprite(b,60).tobytes()


def test_independent_timing_and_bounds():
    w=Widgets({"a":Binding("mean",10,20,"曲线",period=.5),
               "b":Binding("gpu",100,200,period=5)}, {})
    w.update(EXAMPLE,0)
    data=replace(EXAMPLE,gpu=12,core_temps=(70,))
    w.update(data,.1)
    assert w.values["a"]!=70
    w.update(data,.5)
    assert w.values=={"a":70,"b":24}
    for i in range(1,55):
        w.update(data,i)
    assert len(w.history["a"])==40 and w.values["b"]==12


def test_corrupt_data(tmp_path):
    layout.save(tmp_path,"demo",{"a":(0,0,True)})
    layout.path_for(tmp_path,"demo").write_text(
        '{"a":[0,0,true],"_bindings":{"b":{"field":"bad","x":0,"y":0},"c":17}}')
    assert layout.playback(tmp_path,"demo")==({"a":(0,0,True)},None)


def test_dialog_and_undo(tmp_path):
    root=tk.Tk()
    root.geometry("940x640+6300+12")
    app=SimpleNamespace(root=root,full_player=SimpleNamespace(directory=tmp_path,revision=0),
                        full_theme=Mock(get=lambda:"测试"),compose=Mock(),dial_shown=EXAMPLE)
    try:
        root.update()
        ed=Editor(app,"demo",Image.new("RGB",layout.SIZE),[
            ("281,304","CPU 温度",(280,300,330,330),Image.new("RGBA",(50,30),"red"))])
        root.update()
        dlg=ed.configure_data(False)
        root.update()
        assert dlg.binding().field=="cpu_temp"
        for category in dict.fromkeys(f[0] for f in FIELDS.values()):
            dlg.variables["category"].set(category)
            dlg.changed("category")
            assert FIELDS[dlg.binding().field][0]==category
        dlg.variables["category"].set("CPU")
        dlg.changed("category")
        dlg.variables["field"].set("核心平均温 · °C")
        dlg.changed("field")
        dlg.variables["kind"].set("曲线")
        dlg.apply()
        root.update()
        assert ed.win.grab_current()==ed.win
        assert ed.edits["@281,304"].field=="mean"
        dlg=ed.configure_data(True)
        dlg.apply()
        assert ed.name=="+0"
        ed.nudge(1,0,8)
        ed.revert_layer()
        assert "+0" not in ed.items
        ed.undo()
        ed.save()
        edits,widgets=layout.playback(tmp_path,"demo")
        assert edits["281,304"]==(0,0,True)
        assert widgets.offsets["+0"]==(8,0,False)
        assert widgets.active["281,304"].kind=="曲线"
        assert len(widgets.active)==2
    finally:
        root.destroy()


@pytest.mark.parametrize("flip",[True,False])
def test_builtin_overlay_with_caption(tmp_path,flip):
    player=Mock()
    player.present.return_value=("test",1000)
    key=("builtin",None)
    layout.save(tmp_path,layout.BUILTIN,{"@281,304":Binding("mean",320,300,period=.5)})
    full=FullscreenTheme(tmp_path,player,None,lambda *a:None)
    result=full.present(key,flip,EXAMPLE,0,True,ai_pair=("A","B",0))
    assert result.interval==500
    assert full.widgets.values["281,304"]==52.5
    payload=player.present.call_args.args[2]()
    with Image.open(BytesIO(payload)) as frame:
        upright=frame.transpose(Image.Transpose.ROTATE_90 if flip else Image.Transpose.ROTATE_270)
        assert upright.tobytes()==full.image(EXAMPLE,None,overlay=True).tobytes()
