"""Edit independent layers, preserving theme assets, flip and sensor bindings."""
import tkinter as tk
from tkinter import messagebox, ttk
from collections import deque

from PIL import Image, ImageDraw, ImageTk

import theme_panel as panel
import theme_layout as layout
from dashboard_fields import Binding, FIELDS, Snapshot, sprite
from desktop_ui import BG, BLUE, FAMILY, INK, SUB, WHITE, sheet
from telemetry import Readings
from full_telemetry import ExtraReadings

DEFAULT = (0, 0, False)
EXAMPLE = Readings(36, 72, 11.3, 15.7, 24, 58, 1.2, 4, "RTX 2050", 1365, 21.5,
                   ExtraReadings(3480, 45, 43500, 56000, 63, 45, "12:30:00"),
                   (54,58,51,56,50,53,49,52,54,50,51,52), 21.3, 58)


def pieces(source):
    # Only hold one full-size transparent canvas at a time. Capture small
    # bitmaps with the same font metrics, anchors and transforms as the device.
    sprites = []
    plane = Image.new("RGBA", layout.SIZE)
    def capture(key, label):
        box = plane.getbbox()
        if box:
            if key=="281,304":
                label = "CPU 温度 · 数值"
            sprites.append((key, str(label)[:36], box, plane.crop(box)))
            plane.paste(0, box)

    if not source:
        active = []
        def start(key, label, draw):
            if active:
                capture(*active)
            active[:] = [key, label]
            return draw, 0, 0
        panel.draw_dial(plane, 0, 1920, EXAMPLE, None, background=False, group=start)
        capture(*active)
        return layout.BUILTIN, panel.preview_art(True), sprites

    from vendor_theme import Theme, field, readings
    theme = Theme(source[1])
    values = readings(EXAMPLE, panel.cpu_name())
    background = theme.landscape(theme.background)
    kinds = dict(Data="数据", Text="文字", StatuBar="进度条", ArchBar="仪表",
                 Image="图标", Clock="指针", Chart="曲线")
    for layer in theme.layers:
        data = field(layer.settings, "m_data", {})
        label = field(data, "DataName", "")
        if isinstance(data, dict) and label in ("", "StaticText"):
            label = data.get("_Value") or field(data, "ValueWithUnit", "")
        if layer.kind == "Chart":
            theme.chart_values[layer.xy] = deque([.24,.31,.19,.66,.49], maxlen=40)
        tile = Image.new("RGBA", theme.size)
        theme.draw_layer(tile, ImageDraw.Draw(tile), layer, values, 1)
        plane = theme.landscape(tile)
        # Keep full-screen artwork in its original z-order, locked.
        if layer.kind=="Image" and layer.image and all(a>=b for a,b in zip(layer.image.size,theme.size)):
            capture(None, "")
        else:
            capture(layer.key, f"{kinds[layer.kind]}  {label or ''}")
    if not theme.has_live_layers:
        plane = Image.new("RGBA", layout.SIZE)
        theme.draw_summary(plane, values)
        capture("summary","综合监控条")
    return theme.signature, background, sprites


def open_editor(app):
    source = app.theme_source()
    if source and source[0] != "file":
        return
    try:
        key, art, sprites = pieces(source)
    except (OSError, TypeError, ValueError) as exc:
        messagebox.showerror("无法预览主题", str(exc), parent=app.root)
        return
    if not any(s[0] for s in sprites):
        messagebox.showinfo("图层编辑", "该主题没有可单独移动的可见图层。", parent=app.root)
        return
    return Editor(app, key, art, sprites)


class Editor:
    def __init__(self, app, key, art, sprites):
        self.app, self.key = app, key
        self.directory = app.full_player.directory
        self.edits = layout.load(self.directory, key,bindings=True)
        self.history = deque(maxlen=80)
        self.items = {}
        self.images = []
        self.drag = None
        w = min(1200, app.root.winfo_screenwidth()-108, (app.root.winfo_screenheight()-320)*4)
        h = w//4
        self.scale = w/1920
        win = self.win = sheet(app.root, "编辑布局 · "+app.full_theme.get(), w+48, h+226)
        def label(text, x, y, size=14, ink=SUB):
            widget = tk.Label(win, text=text, font=(FAMILY,-size), bg=BG, fg=ink, anchor="w")
            widget.place(x=x,y=y)
            return widget
        def button(x, y, width, name, command, primary=False):
            widget = tk.Button(win, text=name, command=command, font=(FAMILY,-14),
                               fg=WHITE if primary else INK, bg=BLUE if primary else WHITE,
                               relief="flat", bd=0, cursor="hand2")
            widget.place(x=x,y=y,width=width,height=34)
            return widget
        label("图层布局", 22, 14, 21, INK)
        label("示例数据   ·   拖动图层，方向键微调 1 px，按住 Shift 移动 10 px", 134, 20)
        self.canvas = c = tk.Canvas(win, width=w, height=h, bd=0, highlightthickness=0, bg="#111928")
        c.place(x=24,y=60)
        self.add(art,0,0)
        self.original = {}
        self.bound = {}
        for name, title, box, image in sprites:
            item = self.add(image, *box[:2])
            if name is not None:
                self.items[name] = (item, box)
                self.original[name] = (item,box,title)
                self.place(name)
        self.keys = list(self.items)
        self.outline = c.create_rectangle(0,0,0,0,outline="#40DFFF",width=2)
        self.selector = ttk.Combobox(win, state="readonly", font=(FAMILY,-14))
        self.selector.place(x=24,y=h+78,width=min(w-470,370),height=34)
        self.selector.bind("<<ComboboxSelected>>",lambda e:self.select(self.selector.current()))
        self.info = label("", w-425, h+83, 14, INK)
        self.toggle = button(w-178,h+78,88,"隐藏",self.visibility)
        self.revert = button(w-78,h+78,102,"本层复位",self.revert_layer)
        label("可替换选中图层或新增数据。仅当前主题生效，背景与原文件保持不变。",22,h+125,13)
        button(24,h+166,90,"撤销",self.undo)
        button(126,h+166,112,"全部复位",self.reset)
        button(250,h+166,108,"绑定数据",lambda:self.configure_data(False))
        button(370,h+166,114,"＋ 新增数据",lambda:self.configure_data(True))
        button(w-200,h+166,90,"取消",win.destroy)
        button(w-98,h+166,122,"保存并应用",self.save,True)
        c.bind("<ButtonPress-1>",self.press)
        c.bind("<B1-Motion>",self.motion)
        c.bind("<ButtonRelease-1>",lambda e:setattr(self,"drag",None))
        win.bind("<Control-z>",lambda e:self.undo())
        for direction, dx, dy in (("Left",-1,0),("Right",1,0),("Down",0,1),("Up",0,-1)):
            c.bind("<"+direction+">",lambda e,x=dx,y=dy:self.nudge(x,y,10 if e.state&1 else 1))
        self.rebuild(self.keys[0])
        win.after_idle(c.focus_set)
        win.bind("<Destroy>",self.release,add="+")

    def release(self,event):
        if event.widget is self.win:
            self.images.clear()
            self.bound.clear()

    def configure_data(self,new):
        from field_dialog import FieldDialog
        if new:
            name = next(f"+{i}" for i in range(49) if "@+"+str(i) not in self.edits)
            b = Binding("cpu_temp",880,80)
        else:
            name = self.name
            x,y = self.items[name][1][:2]
            b = self.edits.get("@"+name)
            if not b:
                key = {"CPU":"cpu","内存":"ram","GPU":"gpu","1778,302":"gpu_temp",
                       "1542,181":"gpu_mhz","1542,304":"gpu_watts","151,302":"cpu_mhz",
                       "281,181":"ram_used","1904,44":"disk_c","1904,95":"disk_d",
                       "1643,396":"upload","1643,425":"download","RAM":"ram",
                       "VRAM":"vram","VOLUME":"volume","CPU LOAD":"cpu"}.get(name,"cpu_temp")
                b = Binding(key,x,y,limit=FIELDS[key][4])
        return FieldDialog(self,name,b)

    def bind_field(self,name,b):
        self.history.append(self.edits.copy())
        self.edits["@"+name] = b
        dx,dy,_ = self.edits.get(name,DEFAULT)
        self.edits[name] = (dx,dy,False)
        self.rebuild(name)

    def revert_layer(self):
        if "@"+self.name not in self.edits:
            return self.change(DEFAULT)
        self.history.append(self.edits.copy())
        self.edits.pop("@"+self.name)
        self.edits.pop(self.name,None)
        self.rebuild(self.name)

    def rebuild(self,selected):
        for name in self.bound:
            self.canvas.delete(self.items[name][0])
        self.bound.clear()
        self.items = {k:(v[0],v[1]) for k,v in self.original.items()}
        titles = {k:v[2] for k,v in self.original.items()}
        sample = Snapshot(EXAMPLE)
        for tag,b in self.edits.items():
            if not tag.startswith("@"):
                continue
            name = tag[1:]
            if name in self.items:
                self.canvas.itemconfigure(self.items[name][0],state="hidden")
            value = sample.value(b.field)
            if value is None:
                value = b.limit*.55
            tile = sprite(b,value,[b.limit*p/10 for p in [3,5,3,7,4,8]*6])
            item = self.add(tile,b.x,b.y)
            self.bound[name] = self.images.pop()
            self.items[name] = (item,(b.x,b.y,b.x+tile.width,b.y+tile.height))
            cat,_,title,_,_ = FIELDS[b.field]
            titles[name] = f"DIY · {cat} {title} · {b.kind}"
        self.keys = list(self.items)
        for k in self.keys:
            self.place(k)
        self.selector.configure(values=[f"{n:02}    {titles[k]}" for n,k in enumerate(self.keys,1)])
        self.canvas.tag_raise(self.outline)
        self.select(self.keys.index(selected) if selected in self.keys else 0)

    def add(self, image, x, y):
        size = tuple(max(1,round(dim*self.scale)) for dim in image.size)
        self.images.append(ImageTk.PhotoImage(image.resize(size,Image.Resampling.LANCZOS),master=self.win))
        return self.canvas.create_image(round(x*self.scale),round(y*self.scale),anchor="nw",image=self.images[-1])

    def place(self, name):
        item, (x,y,r,b) = self.items[name]
        dx,dy,hidden = self.edits.get(name,DEFAULT)
        if name in self.bound:
            dx,dy = min(1920-r,max(-x,dx)),min(480-b,max(-y,dy))
            self.edits[name] = (dx,dy,hidden)
        self.canvas.coords(item,round((x+dx)*self.scale),round((y+dy)*self.scale))
        self.canvas.itemconfigure(item,state="hidden" if hidden else "normal")

    def select(self,index):
        self.selector.current(index)
        self.name = self.keys[index]
        self.canvas.focus_set()
        self.highlight()

    def highlight(self):
        dx,dy,hidden = self.edits.get(self.name,DEFAULT)
        _,(x,y,r,b) = self.items[self.name]
        s = self.scale
        self.canvas.coords(self.outline,(x+dx)*s-2,(y+dy)*s-2,(r+dx)*s+2,(b+dy)*s+2)
        self.canvas.itemconfigure(self.outline,dash=(4,3) if hidden else "")
        self.toggle.configure(text="显示" if hidden else "隐藏")
        self.revert.configure(text="删除数据" if self.name.startswith("+") else "本层复位")
        self.info.configure(text=f"偏移    X  {dx:+d}      Y  {dy:+d}   px")

    def press(self,e):
        self.drag = None
        hits = self.canvas.find_overlapping(e.x-2,e.y-2,e.x+2,e.y+2)
        options = [(box[2]-box[0])*(box[3]-box[1]) for item,box in self.items.values() if item in hits]
        if not options:
            return
        names = [k for k,(item,box) in self.items.items() if item in hits]
        name = self.name if self.name in names else names[options.index(min(options))]
        self.select(self.keys.index(name))
        self.drag = (e.x,e.y,self.edits.get(name,DEFAULT),self.edits.copy())

    def motion(self,e):
        if not self.drag:
            return
        x,y,(dx,dy,hidden),original = self.drag
        self.move(dx+round((e.x-x)/self.scale),dy+round((e.y-y)/self.scale),original)

    def nudge(self,x,y,step):
        dx,dy,_ = self.edits.get(self.name,DEFAULT)
        self.move(dx+x*step,dy+y*step)

    def move(self,dx,dy,original=None):
        _,(x,y,r,b) = self.items[self.name]
        self.change((min(1920-r,max(-x,dx)),min(480-b,max(-y,dy)),False),original)

    def visibility(self):
        dx,dy,hidden = self.edits.get(self.name,DEFAULT)
        self.change((dx,dy,not hidden))

    def change(self,value,original=None):
        if self.edits.get(self.name,DEFAULT)==value:
            return
        if original is None or not self.history or self.history[-1] is not original:
            self.history.append(self.edits.copy() if original is None else original)
        if value==DEFAULT:
            self.edits.pop(self.name,None)
        else:
            self.edits[self.name]=value
        self.place(self.name)
        self.highlight()
        self.canvas.focus_set()

    def restore(self,edits):
        self.edits=edits
        self.rebuild(self.name)
        self.canvas.focus_set()

    def reset(self):
        if self.edits:
            self.history.append(self.edits.copy())
            self.restore({})

    def undo(self):
        if self.history:
            self.restore(self.history.pop())

    def save(self):
        try:
            layout.save(self.directory,self.key,self.edits)
        except OSError as exc:
            messagebox.showerror("布局保存失败",str(exc),parent=self.win)
            return
        self.win.destroy()
        if getattr(self.app,"_ui",None) is not None:
            self.app._ui.saved("主题布局已保存")
        self.app.full_player.revision += 1
        self.app.preview_due = 0
        self.app.compose()
