"""Configure a numeric data layer without changing the active screen."""
import tkinter as tk
from tkinter import ttk
from PIL import ImageTk
from desktop_ui import BG, BLUE, FAMILY, INK, SUB, WHITE, sheet
from dashboard_fields import Binding, COLORS, FIELDS, KINDS, TIMES, Snapshot, sprite


class FieldDialog:
    def __init__(self,editor,name,initial):
        self.editor,self.name,self.initial = editor,name,initial
        win = self.win = sheet(editor.win,"全屏主题 · DIY 数据",546,568)
        win.bind("<Destroy>",self.release,add="+")
        self.variables = {}
        self.inputs = {}
        category = FIELDS[initial.field][0]
        self.cores = len(getattr(getattr(editor.app,"dial_shown",None),"core_temps",()) or ())
        def label(text,x,y,size=13,color=SUB):
            w = tk.Label(win,text=text,bg=BG,fg=color,font=(FAMILY,-size),anchor="w")
            w.place(x=x,y=y)
            return w
        def control(key,title,x,y,value,choices=None,width=238):
            label(title,x,y)
            v = self.variables[key] = tk.StringVar(win,value=str(value))
            if choices is not None:
                w = ttk.Combobox(win,textvariable=v,values=choices,state="readonly",font=(FAMILY,-14))
                w.bind("<<ComboboxSelected>>",lambda e:self.changed(key))
            else:
                w = ttk.Entry(win,textvariable=v,font=(FAMILY,-14))
                w.bind("<KeyRelease>",lambda e:self.preview())
            self.inputs[key]=w
            w.place(x=x,y=y+23,width=width,height=31)
        label("新增数据" if name not in editor.items else "绑定数据",20,11,20,INK)
        self.status=label("",169,19)
        self.panel = tk.Label(win,bg="#101827",bd=0)
        self.panel.place(x=22,y=52,width=502,height=100)
        control("category","分类",22,160,category,list(dict.fromkeys(f[0] for f in FIELDS.values())),120)
        control("source","数据源",154,160,"自动",(),142)
        control("field","监测项目",308,160,"",(),216)
        control("kind","显示形式",22,226,initial.kind,KINDS,152)
        control("unit","单位",188,226,initial.unit,(),152)
        control("places","小数位数",354,226,initial.places,(0,1,2),170)
        control("period","刷新间隔（秒）",22,292,initial.period,TIMES,152)
        control("size","字号（12–56 px）",188,292,initial.size,width=152)
        control("limit","量程上限（显示单位）",354,292,initial.limit,width=170)
        control("prefix","文字前缀（可空）",22,358,initial.prefix,width=152)
        control("threshold","变红阈值（空为固定）",188,358,"" if initial.threshold is None else initial.threshold,width=152)
        control("empty","读数缺失时",354,358,"隐藏" if initial.hide_missing else "显示横线",("显示横线","隐藏"),170)
        self.color = initial.color
        self.swatches = []
        for i,color in enumerate(COLORS):
            swatch=tk.Button(win,bg=color,bd=0,cursor="hand2",activebackground=color,
                             command=lambda c=color:self.tint(c))
            swatch.place(x=22+i*42,y=432,width=32,height=28)
            self.swatches.append(swatch)
        self.hint=label("",22,474)
        tk.Button(win,text="取消",command=win.destroy,bg=WHITE,fg=INK,bd=0,font=(FAMILY,-14)).place(
            x=296,y=512,width=100,height=34)
        tk.Button(win,text="应用到布局",command=self.apply,bg=BLUE,fg=WHITE,bd=0,font=(FAMILY,-14)).place(
            x=408,y=512,width=116,height=34)
        self.changed("initial")
        self.tint(initial.color)
        self.tick()

    def release(self,event):
        if event.widget is self.win:
            if getattr(self,"job",None):
                self.win.after_cancel(self.job)
            if self.editor.win.winfo_exists():
                self.editor.win.grab_set()

    def tint(self,color):
        self.color=color
        for swatch,c in zip(self.swatches,COLORS):
            swatch.configure(text="✓" if color==c else "")
        self.preview()

    def changed(self,what):
        v = self.variables
        category = v["category"].get()
        if what in ("initial","category"):
            sources = list(dict.fromkeys(f[1] for f in FIELDS.values() if f[0]==category and f[1]!="自动"))
            self.inputs["source"].configure(values=["自动"]+sources)
            v["source"].set(FIELDS[self.initial.field][1] if what=="initial" and "@"+self.name in self.editor.edits else "自动")
        if what in ("initial","category","source"):
            source=v["source"].get()
            self.fields = {f[2]+(" · "+f[3] if f[3] else ""):k for k,f in FIELDS.items()
                           if f[0]==category and source in ("自动",f[1])
                           and (not k.startswith("core") or not k[4:].isdigit() or int(k[4:])<self.cores
                                or k==self.initial.field)}
            self.inputs["field"].configure(values=list(self.fields))
            selected = self.initial.field if what=="initial" else self.fields.get(v["field"].get())
            v["field"].set(next((k for k,f in self.fields.items() if f==selected),next(iter(self.fields))))
        key = self.fields[v["field"].get()]
        _,_,_,unit,limit = FIELDS[key]
        self.inputs["unit"].configure(values=("默认","隐藏","°F") if unit=="°C" else ("默认","隐藏"))
        if what in ("category","source","field"):
            v["unit"].set("默认")
            v["limit"].set(str(limit))
            v["threshold"].set("")
        if what=="unit" and unit=="°C":
            v["limit"].set("212" if v["unit"].get()=="°F" else "100")
            v["threshold"].set("")
        self.preview()

    def binding(self):
        d = {k:v.get() for k,v in self.variables.items()}
        return Binding(self.fields[d["field"]],self.initial.x,self.initial.y,d["kind"],d["unit"],
                       int(d["places"]),float(d["period"]),self.color,
                       float(d["threshold"]) if d["threshold"].strip() else None,
                       float(d["limit"]),int(d["size"]),d["empty"]=="隐藏",d["prefix"])

    def tick(self):
        self.preview()
        self.job=self.win.after(1000,self.tick)

    def preview(self):
        try:
            b = self.binding()
        except (ValueError,KeyError,OverflowError):
            self.hint.configure(text="请检查字号、量程、阈值或前缀（最多 12 字）。",fg="#BE3434")
            return None
        value = Snapshot(getattr(self.editor.app,"dial_shown",None)).value(b.field)
        source = FIELDS[b.field][1]
        if b.field=="cpu_temp":
            if getattr(getattr(self.editor.app,"dial_shown",None),"ec_cpu",None) is not None:
                source = "荣耀 EC"
            elif value is not None:
                source = "Core Temp"
        self.status.configure(text=source+("   ·   暂无读数" if value is None else "   ·   当前读数"))
        self.hint.configure(text=("请先启动 Core Temp，读数可用后会自动显示。" if source=="Core Temp" and value is None
                                  else "曲线预览为示意，保存后记录最近 40 次读数。" if b.kind=="曲线"
                                  else "应用后可拖动位置，点「保存并应用」发送到小屏。"),fg=SUB)
        tile = sprite(b,value,[b.limit*i/10 for i in (2,4,3,6,5,7)*6])
        tile.thumbnail((480,91))
        self.image = ImageTk.PhotoImage(tile,master=self.win)
        self.panel.configure(image=self.image)
        return b

    def apply(self):
        b = self.preview()
        if b is not None:
            self.editor.bind_field(self.name,b)
            self.win.destroy()
