"""Windows desktop controls. The display and USB workers never touch this view."""
from functools import lru_cache
from pathlib import Path
import os
import chapters
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageFont, ImageTk

BG, SIDE = "#F7F8FA", "#EDF0F5"
INK, SUB, LIGHT = "#1C2027", "#667181", "#858E9C"
BLUE, WHITE, HAIR = "#0076F4", "#FFFFFF", "#E2E6ED"
MODES = (("fullscreen","全屏监控","screen"),("reading","小说阅读","book"),
         ("music","黑胶音乐","music"),("ai","AI 任务","spark"))
VIDEO = (("loop","唱片循环硬解"),("loop-qsv","循环 · Intel QSV"),("loop-nvenc","循环 · NVIDIA NVENC"),
         ("x264","实时 · 软件编码"),("qsv","实时 · Intel QSV"),("nvenc","实时 · NVIDIA NVENC"))
DELTA = (("","分层硬解"),("x264","帧间差分 · 软件编码"),("qsv","帧间差分 · Intel QSV"),("nvenc","帧间差分 · NVIDIA NVENC"))
ENC = ("自动编码","UTF-8","GB18030","UTF-16")
W,H=940,740
PREVIEW_Y, PREVIEW_H = 64, W//4
PIN_X, PIN_Y, PIN_SIZE = W-46, PREVIEW_Y+7, 28
FOOTER_H = 56
# Rows in each settings card. The inline book/chapter strip stays at y=392.
CONTROL_ROWS = {"fullscreen": (3,2), "reading": (2,3), "music": (3,4), "ai": (2,3)}


def control_layout(mode, available):
    """Fit the rows to the window, then scroll only beyond their minimum height."""
    top = 479 if mode=="reading" else 393
    rows = CONTROL_ROWS[mode]
    gap, footer = 14, 62
    room = available - top - (len(rows)-1)*gap - footer
    pitch = max(54,min(72,room//sum(rows)))
    cards = []
    for count in rows:
        cards.append((top,pitch*count,count))
        top += count*pitch + gap
    return top-gap+footer, cards


FAMILY="Microsoft YaHei UI"

@lru_cache(maxsize=26)
def face(px,bold):
    from installation import system_font
    return ImageFont.truetype(system_font(Path(os.environ.get("WINDIR",r"C:\Windows"))/"Fonts",bold),
                              px,layout_engine=ImageFont.Layout.BASIC)


def filtered(options,query):
    q=query.strip().casefold()
    if not q:
        return options
    number=chapters.requested_number(q)
    if number is not None:
        exact,partial=[],[]
        for name in options:
            if chapters.heading_number(name,"auto")==number:
                exact.append(name)
            elif q in name.casefold():
                partial.append(name)
        return exact+partial
    return [s for s in options if q in s.casefold()]


class Painter:
    """Static vector artwork. Rebuilt on edits and resizing, never per video frame."""
    def __init__(self,w=W,h=H,transparent=False,top=0):
        self.top=top
        self.im=Image.new("RGBA" if transparent else "RGB",(w*2,h*2),0 if transparent else BG)
        self.d=ImageDraw.Draw(self.im)

    def box(self,x,y,w,h,r,color,edge=None):
        y-=self.top
        self.d.rounded_rectangle(tuple(round(a*2) for a in (x,y,x+w,y+h)),
                                  round(2*r),fill=color,outline=edge,width=2)
    def rule(self,x,y,end):
        y-=self.top
        self.d.line((x*2,y*2,end*2,y*2),fill=HAIR,width=2)

    def txt(self,x,y,s,n=15,c=INK,b=False,anchor="l",limit=None):
        f=face(round(n*2),b)
        s=str(s).replace("\n"," ")
        if limit and f.getlength(s)>limit*2:
            s=s[:int(limit*2/n)]
            while s and f.getlength(s+"…")>limit*2:
                s=s[:-1]
            s+="…"
        self.d.text((x*2,(y-self.top)*2-1),s,fill=c,font=f,anchor=anchor+"m")

    def icon(self,k,x,y,size=22,c=BLUE):
        y-=self.top
        sc=size/12
        def pt(a,b):
            return (round(x*2+(a-12)*sc),round(y*2+(b-12)*sc))
        width=max(2,round(sc*1.85))
        def line(*points):
            pp=[pt(*p) for p in points]
            self.d.line(pp,fill=c,width=width,joint="curve")
            for a,b in (pp[0],pp[-1]):
                r=(width-1)/2
                self.d.ellipse((a-r,b-r,a+r,b+r),fill=c)
        def rect(a,b,d,e,r=2,filled=False):
            self.d.rounded_rectangle((*pt(a,b),*pt(d,e)),round(r*sc),fill=c if filled else None,outline=c,width=width)
        def dot(a,b,r,fill=False):
            self.d.ellipse((*pt(a-r,b-r),*pt(a+r,b+r)),outline=c,width=width,fill=c if fill else None)
        if k=="screen":
            rect(1.5,3,22.5,17,2.7);line((12,17),(12,21));line((7,21),(17,21))
        elif k=="book":
            for s in (-1,1):
                line((12,6),(12+4*s,4),(12+10*s,4),(12+10*s,19),(12+5*s,19),(12,21))
            line((12,6),(12,21))
        elif k=="music":
            line((7,17),(7,5),(20,2),(20,15));line((7,9),(20,6))
            for a,b in ((4.6,18),(17.5,15.5)):
                self.d.ellipse((*pt(a-3.3,b-2.6),*pt(a+3.3,b+2.6)),fill=c)
        elif k=="spark":
            line((10,4),(12.3,10),(18.5,13),(12.3,15.1),(10,22),(7.7,15.1),(1.5,13),(7.7,10),(10,4))
            line((19,1),(19,7));line((16,4),(22,4))
        elif k=="layers":
            line((12,2),(22,7),(12,12),(2,7),(12,2))
            for h in (11.8,16.6):line((2,h),(12,h+5),(22,h))
        elif k=="key":
            rect(1,4.5,23,19.5)
            for i in range(5):
                for j in (9,12.5):dot(5+i*3.5,j,.7,True)
            line((8,16),(16,16))
        elif k=="settings":
            for a,b in ((6,9),(12,16),(18,7)):
                line((2,a),(b-2.5,a));line((b+2.5,a),(22,a));dot(b,a,2.3)
        elif k=="open":
            line((2,18),(2,5),(9,5),(11,8),(20,8),(20,11))
            line((2,19),(5,11),(22,11),(19,19),(2,19))
        elif k=="pin":
            line((7,3),(17,3),(16,11),(20,15),(4,15),(8,11),(7,3))
            line((12,15),(12,22))
        elif k=="share":
            line((7,9),(4,9),(4,21),(20,21),(20,9),(17,9))
            line((12,14),(12,2));line((7.5,6.5),(12,2),(16.5,6.5))
        elif k=="rotate":
            self.d.arc((*pt(3,3),*pt(21,21)),205,510,fill=c,width=width)
            line((2,3),(2.5,9),(8.5,8))
        elif k=="palette":
            rect(2,3,20,21,3);line((2,14),(8,9),(19,20));dot(14,8,1.4,True)
        elif k=="sd":
            line((4,21),(4,8),(10,2),(19,2),(19,21),(4,21))
            for a in (10,13,16):line((a,6),(a,10))
        elif k=="sun":
            dot(12,12,5)
            for dx,dy in ((0,10),(7,7),(10,0),(7,-7),(0,-10),(-7,-7),(-10,0),(-7,7)):
                line((12+dx*.79,12+dy*.79),(12+dx,12+dy))
        elif k=="caption":
            rect(2,4,22,20,3);line((6,10),(17,10));line((6,14),(13,14))
        elif k=="data":
            for a,b in ((4,15),(9,11),(14,7),(19,3)):rect(a,b,a+2,20,1,True)
        elif k=="disc":
            dot(12,12,10);dot(12,12,3);self.d.arc((*pt(5,5),*pt(19,19)),189,264,fill=c,width=width)
        elif k=="alert":
            line((2,12),(6,12),(9,4),(14,20),(17,12),(22,12))
        elif k in ("left","right","prev","next","down"):
            line(*{"left":((15,5),(8,12),(15,19)),"right":((9,5),(16,12),(9,19)),"prev":((18,15),(12,9),(6,15)),
                   "next":((6,9),(12,15),(18,9)),"down":((6,9),(12,15),(18,9))}[k])
        elif k=="device":rect(1,6,23,18,3);line((6,12),(9,12),(11,9),(14,15),(16,12),(19,12))
        elif k=="search":
            dot(10,10,7);line((15,15),(21,21))
        elif k=="plus":
            line((4,12),(20,12));line((12,4),(12,20))
        elif k=="check":
            line((4,12),(10,18),(20,6))

    def logo(self,x,y):
        self.box(x,y,40,40,11,"#1168FC")
        for i in range(1,13):
            self.box(x+i*.55,y+i*.45,40-i*1.12,40-i*.95,10,
                     "#%02x%02xff"%(17+i,104+i*4))
        self.box(x+6,y+10,28,17,4,WHITE)
        self.box(x+8.5,y+12.5,23,12,2,"#2181FD")
        self.box(x+14,y+29,12,2,1,WHITE)
        for j,h in enumerate((3,6,9,5,3)):
            self.box(x+13+j*3.1,y+18.5-h/2,1.4,h,.7,WHITE)

    def card(self,x,y,w,h,rows=1):
        self.box(x,y+2,w,h,16,"#EDEFF3")
        self.box(x,y,w,h,16,WHITE,"#E6E9EF")
        for i in range(1,rows):
            self.rule(x+20,y+round(h*i/rows),x+w-20)

    def tile(self,x,y,k,c):
        self.box(x-14,y-14,28,28,7,c)
        self.icon(k,x,y,18,WHITE)

    def photo(self,size):
        return ImageTk.PhotoImage(self.im.resize(size,Image.Resampling.LANCZOS))

def work_area(root,x,y,w,h):
    """Nearest monitor, excluding the taskbar. Also handles a removed monitor."""
    if os.name=="nt":
        import ctypes as c
        from ctypes import wintypes as wt
        class Info(c.Structure):
            _fields_=[("size",wt.DWORD),("monitor",wt.RECT),("work",wt.RECT),("flags",wt.DWORD)]
        api=c.windll.user32
        rect=wt.RECT(x,y,x+w,y+h)
        api.MonitorFromRect.restype=wt.HANDLE
        handle=api.MonitorFromRect(c.byref(rect),2)
        info=Info(c.sizeof(Info))
        if handle and api.GetMonitorInfoW(wt.HANDLE(handle),c.byref(info)):
            a=info.work
            return a.left,a.top,a.right,a.bottom
    return 0,0,root.winfo_screenwidth(),root.winfo_screenheight()


def fit_window(bounds,area,minimum,margin):
    x,y,w,h=bounds
    l,t,r,b=area
    w=min(max(w,minimum[0]),max(1,r-l-margin//3))
    h=min(max(h,minimum[1]),max(1,b-t-margin))
    return max(l,min(x,r-w-margin//3)),max(t,min(y,b-h-margin)),w,h


def sheet(root,title,w,h):
    win=tk.Toplevel(root,bg=BG)
    win.withdraw()
    win.transient(root)
    win.title(title)
    win.resizable(False,False)
    win.factor=min(2.,max(1.,root.winfo_fpixels("1i")/96),
                   (root.winfo_screenheight()-95)/h,(root.winfo_screenwidth()-40)/w)
    win.px=lambda n:round(n*win.factor)
    w,h=win.px(w),win.px(h)
    x=root.winfo_rootx()+(root.winfo_width()-w)//2
    y=root.winfo_rooty()+(root.winfo_height()-h)//2
    x,y,w,h=fit_window((x,y,w,h),work_area(root,x,y,w,h),(1,1),win.px(50))
    win.geometry(f"{w}x{h}+{x}+{y}")
    win.bind("<Escape>",lambda e:win.destroy())
    win.deiconify()
    win.grab_set()
    return win


def pick(root,title,options,current,done,search=False):
    items=list(options)
    if not items:
        return
    height=min(12,len(items))
    win=sheet(root,title,452,min(root.winfo_screenheight()-100,106+height*30+(48 if search else 0)))
    px=win.px
    def label(s):
        tk.Label(win,text=s,font=(FAMILY,-px(20),"bold"),bg=BG,fg=INK).pack(anchor="w",padx=20,pady=(14,10))
    label(title)
    q=tk.StringVar()
    if search:
        bar=tk.Frame(win,bg=WHITE,highlightbackground="#CED4DD",highlightthickness=1)
        bar.pack(fill="x",padx=20,pady=(0,10))
        entry=tk.Entry(bar,textvariable=q,relief="flat",font=(FAMILY,-px(15)),fg=INK,highlightthickness=0)
        entry.pack(fill="x",padx=9,pady=6)
    group=tk.Frame(win,bg=WHITE)
    group.pack(fill="both",expand=True,padx=20)
    values=tk.StringVar()
    lb=tk.Listbox(group,listvariable=values,font=(FAMILY,-px(16)),fg=INK,bg=WHITE,
                  highlightthickness=0,bd=0,activestyle="none",selectbackground=BLUE,
                  selectforeground=WHITE,exportselection=False)
    sb=ttk.Scrollbar(group,orient="vertical",command=lb.yview)
    sb.pack(side="right",fill="y")
    lb.configure(yscrollcommand=sb.set)
    lb.pack(side="left",fill="both",expand=True)
    tip=tk.StringVar()
    tk.Label(win,textvariable=tip,font=(FAMILY,-px(13)),fg=SUB,bg=BG).pack(anchor="w",padx=20,pady=10)
    def choose(event=None):
        if event and event.widget==lb and event.type==tk.EventType.ButtonRelease:
            bounds=lb.bbox(lb.nearest(event.y)) if lb.size() else None
            if not bounds or event.y>=bounds[1]+bounds[3]:
                return
        if lb.curselection():
            item=lb.get(lb.curselection()[0])
            win.destroy()
            done(item)
        return "break"
    def select(idx):
        lb.selection_clear(0,"end")
        if lb.size():
            idx=max(0,min(lb.size()-1,idx))
            lb.selection_set(idx)
            lb.activate(idx)
            lb.see(idx)
        return "break"
    def update(*_):
        view=filtered(items,q.get())
        values.set(tuple(view))
        select(view.index(current) if not q.get() and current in view else 0)
        tip.set(f"{len(view)} 项    ·    单击或按 Enter 选择" if view else "没有匹配的项目")
    win.step_selection=lambda d:select((lb.curselection() or [0])[0]+d)
    q.trace_add("write",update)
    update()
    lb.bind("<ButtonRelease-1>",choose)
    win.bind("<Return>",choose)
    if search:
        for key,direction in (("Up",-1),("Down",1)):
            entry.bind("<"+key+">",lambda e,d=direction:select((lb.curselection() or [0])[0]+d))
        entry.focus_set()
    else:
        lb.focus_set()


def shortcut_editor(app):
    win=sheet(app.root,"快捷键",472,344)
    px=win.px
    p=Painter(472,344)
    p.txt(24,31,"全局快捷键",22,INK,True)
    p.card(22,60,428,159,3)
    p.txt(25,244,"翻页键仅在阅读时生效。切换键在后台也可使用。",13,SUB)
    p.txt(25,264,"可输入方向键、PgUp、F1–F24 或 Alt+J 等组合。",13,SUB)
    p.box(354,291,94,34,9,BLUE)
    p.txt(401,308,"保存",15,WHITE,True,"m")
    p.txt(58,308,"恢复默认",14,BLUE,False,"m")
    p.txt(309,308,"取消",14,SUB,False,"m")
    cv=tk.Canvas(win,highlightthickness=0)
    cv.pack(fill="both",expand=True)
    fields=[]
    for i,(name,key) in enumerate(zip(("向前翻页","向后翻页","切换显示模式"),app.hotkey_pair)):
        y=87+53*i
        p.txt(42,y,name)
        p.box(236,y-17,193,34,8,"#F1F3F7")
        ent=tk.Entry(win,font=("Segoe UI",-px(16)),relief="flat",fg=INK,bg="#F1F3F7",justify="center")
        ent.insert(0,key)
        ent.place(x=px(240),y=px(y-13),width=px(183),height=px(26))
        fields.append(ent)
    cv.image=p.photo((px(472),px(344)))
    cv.create_image(0,0,anchor="nw",image=cv.image)
    def save(e=None):
        error=app.commit_keys(tuple(f.get().strip() for f in fields))
        if error:
            cv.delete("error")
            cv.create_rectangle(px(10),px(223),px(465),px(286),fill=BG,outline="",tags="error")
            cv.create_text(px(26),px(254),text=error,width=px(414),anchor="w",fill="#C03936",font=(FAMILY,-px(14)),tags="error")
        else:
            win.destroy()
            app.ui.invalidate()
    def press(e):
        x,y=e.x/win.factor,e.y/win.factor
        if 290<=y<=328:
            if 351<=x<=451:save()
            elif 277<=x<=342:win.destroy()
            elif 17<=x<=101:
                for f,k in zip(fields,("Up","Down","End")):
                    f.delete(0,"end")
                    f.insert(0,k)
    cv.bind("<Button-1>",press)
    cv.bind("<Motion>",lambda e:cv.configure(cursor="hand2" if e.y>289 and (e.x<101 or e.x>276) else ""))
    win.bind("<Return>",save)
    fields[0].focus_set()




class ChapterResults:
    """Shared matching and keyboard navigation for both chapter inputs."""
    def search(self):
        a=self.app
        query=self.query.get().strip()
        n=chapters.requested_number(query)
        if n is not None:
            ch=a.chapter_by_number.get(n)
            self.matches=[ch.title] if ch else []
        else:
            self.matches=filtered(list(a.chapter_by_title),query)
        self.result.delete(0,"end")
        if self.matches:
            self.result.insert("end",*self.matches)
            self.select(0)
        else:
            self.result.insert("end","没有匹配的章节" if a.chapter_by_title else a.chapter_note.get())
        self.opened=True
        self.position_list()

    def select(self,i):
        i=max(0,min(i,len(self.matches)-1))
        self.result.selection_clear(0,"end")
        self.result.selection_set(i)
        self.result.activate(i)
        self.result.see(i)

    def step(self,d):
        if not self.opened:self.search()
        elif self.matches:self.select((self.result.curselection() or [0])[0]+d)
        return "break"

    def click(self,event):
        if self.matches:
            i=self.result.nearest(event.y)
            bounds=self.result.bbox(i)
            if bounds and bounds[1]<=event.y<bounds[1]+bounds[3]:
                self.select(i)
                self.submit()
        return "break"


class ChapterSearch(ChapterResults):
    """An entry and a list inside the reading canvas, never a separate window."""
    def __init__(self,ui):
        self.ui=ui
        self.app=a=ui.app
        self.query=tk.StringVar(ui.cv)
        self.entry=e=tk.Entry(ui.cv,textvariable=self.query,relief="flat",bd=0,
            highlightthickness=0,bg="#F0F2F6",fg=INK,insertbackground=BLUE,selectbackground=BLUE)
        self.hint=tk.Label(ui.cv,text="章号或关键词",anchor="w",bg="#F0F2F6",fg=SUB,bd=0,padx=0)
        self.hint.bind("<Button-1>",lambda _:self.focus())
        self.panel=tk.Frame(ui.cv,bg=WHITE,highlightbackground="#CFD6E1",highlightthickness=1)
        self.result=tk.Listbox(self.panel,relief="flat",bd=0,highlightthickness=0,activestyle="none",
            exportselection=False,takefocus=False,fg=INK,bg=WHITE,selectbackground=BLUE,selectforeground=WHITE)
        self.scroll=ttk.Scrollbar(self.panel,command=self.result.yview,takefocus=False)
        self.scroll.pack(side="right",fill="y")
        self.result.configure(yscrollcommand=self.scroll.set)
        self.result.pack(side="left",fill="both",expand=True,padx=5,pady=5)
        self.result.bind("<Button-1>",self.click)
        self.opened=False
        self.visible=False
        self.matches=[]
        self.query.trace_add("write",self.typed)
        e.bind("<Return>",self.submit)
        e.bind("<KP_Enter>",self.submit)
        e.bind("<Escape>",self.cancel)
        e.bind("<FocusIn>",lambda _:self.hint.place_forget())
        e.bind("<FocusOut>",lambda _:self.ui.root.after_idle(self.blur))
        for key,step in (("Down",1),("Up",-1)):
            e.bind("<"+key+">",lambda _,d=step:self.step(d))
        a.chapter_note.trace_add("write",self.index_changed)

    def index_changed(self,*_):
        if self.app.chapter_note.get()=="正在读取章节…":
            self.close()
            self.query.set("")
        elif self.opened and self.app.chapter_by_title:
            self.search()

    def editing(self):
        return self.visible and self.ui.root.focus_get() is self.entry

    def position(self):
        u=self.ui
        self.visible=not u.view and u.app.screen_mode=="reading" and bool(u.app.path)
        if not self.visible:
            self.hide()
            return
        x,y=u.project(389,416)
        font=(FAMILY,-round(14*u.scale))
        self.entry.configure(font=font)
        self.hint.configure(font=font)
        self.result.configure(font=font)
        self.place=dict(x=x,y=y,width=round(163*u.scale),height=round(26*u.scale))
        self.entry.place(**self.place)
        self.show_hint()
        if self.opened:self.position_list()

    def show_hint(self):
        if self.visible and not self.query.get() and not self.editing():
            self.hint.place(**self.place)
            self.hint.lift()
        else:self.hint.place_forget()

    def hide(self):
        self.close()
        if self.ui.root.focus_get() is self.entry:self.ui.cv.focus_set()
        self.entry.place_forget()
        self.hint.place_forget()
        self.visible=False

    def focus(self):
        if self.visible:
            self.ui.reveal(390,470)
            self.entry.focus_set()
            self.entry.selection_range(0,"end")
            self.hint.place_forget()

    def blur(self):
        if not self.app.closing and not self.editing():
            self.close()
            self.show_hint()

    def close(self):
        self.panel.place_forget()
        self.opened=False
        self.matches=[]
        self.result.delete(0,"end")

    def cancel(self,event=None):
        self.close()
        self.ui.cv.focus_set()
        self.query.set("")
        self.show_hint()
        return "break"

    def typed(self,*_):
        if self.visible:
            self.show_hint()
            if self.editing() or self.opened:self.search()

    def toggle(self):
        if self.opened:
            self.cancel()
        else:
            self.focus()
            self.search()

    def position_list(self):
        u=self.ui
        x,y=u.project(359,451)
        h=round(min(206,max(44, min(8,len(self.matches))*24+14))*u.scale)
        below=u.body_bottom-y-6
        above=u.project(359,407)[1]-u.bar_height-6
        if below<h and above>below:
            h=min(h,above)
            y=u.bar_height+above+6-h
        else:
            h=min(h,below)
        self.panel.place(x=x,y=y,width=round(399*u.scale),height=max(1,h))
        self.panel.lift()

    def submit(self,event=None):
        if not self.opened:
            self.focus()
            self.search()
            if not self.query.get().strip():return "break"
        if not self.matches:
            self.focus()
            return "break"
        title=self.matches[(self.result.curselection() or [0])[0]]
        self.cancel()
        self.app.chapter_text.set(title)
        self.app.jump_chapter()
        return "break"


class TrayChapter(ChapterResults):
    """Small independent window. Tk hides transient children of a withdrawn root."""
    def __init__(self,app):
        self.app=app
        self.pending=False
        self.opened=False
        self.matches=[]
        w=self.win=tk.Toplevel(app.root,bg=BG)
        w.withdraw()
        w.title("跳转章节")
        w.resizable(False,False)
        w.attributes("-topmost",True)
        w.protocol("WM_DELETE_WINDOW",self.cancel)
        w.bind("<Escape>",self.cancel)
        w.bind("<Control-g>",self.focus)
        w.step_selection=self.step
        scale=min(1.5,max(1.,w.winfo_fpixels("1i")/96))
        px=lambda n:round(n*scale)
        font=(FAMILY,-px(14))
        width=px(422)
        x=max(0,(w.winfo_screenwidth()-width)//2)
        y=max(0,(w.winfo_screenheight()-px(225))//2)
        w.geometry(f"+{x}+{y}")
        body=tk.Frame(w,bg=BG,width=width,height=px(128))
        body.pack()
        tk.Label(body,text=app.path.stem,anchor="w",font=(FAMILY,-px(15),"bold"),
                 bg=BG,fg=INK).place(x=px(18),y=px(12),width=px(386))
        field=tk.Frame(body,bg=WHITE,highlightthickness=1,highlightbackground=BLUE)
        field.place(x=px(18),y=px(46),width=px(302),height=px(36))
        self.query=tk.StringVar(w)
        e=self.entry=tk.Entry(field,textvariable=self.query,bd=0,highlightthickness=0,
            font=font,bg=WHITE,fg=INK,insertbackground=BLUE,selectbackground=BLUE)
        e.pack(fill="both",expand=True,padx=px(9))
        tk.Button(body,text="跳转",font=font,relief="flat",bd=0,bg=BLUE,fg=WHITE,
                  activebackground="#0063CE",activeforeground=WHITE,cursor="hand2",
                  command=self.submit).place(x=px(330),y=px(46),width=px(74),height=px(36))
        tk.Label(body,text="输入章号或标题关键词    ↵ 跳转    Esc 取消",anchor="w",
                 font=(FAMILY,-px(12)),bg=BG,fg=SUB).place(x=px(18),y=px(92))
        self.panel=tk.Frame(w,bg=WHITE)
        self.result=tk.Listbox(self.panel,bd=0,highlightthickness=0,activestyle="none",
            font=font,width=1,exportselection=False,takefocus=False,fg=INK,bg=WHITE,
            selectbackground=BLUE,selectforeground=WHITE)
        scroll=ttk.Scrollbar(self.panel,command=self.result.yview,takefocus=False)
        scroll.pack(side="right",fill="y")
        self.result.configure(yscrollcommand=scroll.set)
        self.result.pack(side="left",fill="both",expand=True,padx=4,pady=4)
        self.result.bind("<Button-1>",self.click)
        for key in ("Return","KP_Enter"):
            e.bind("<"+key+">",self.submit)
        for key,d in (("Down",1),("Up",-1)):
            e.bind("<"+key+">",lambda _,step=d:self.step(step))
        self.query_trace=self.query.trace_add("write",self.typed)
        self.trace=app.chapter_note.trace_add("write",self.index_changed)
        w.deiconify()
        w.grab_set()

    def focus(self,event=None):
        self.win.deiconify()
        self.win.lift()
        self.entry.focus_force()
        self.entry.selection_range(0,"end")
        return "break"

    def position_list(self):
        self.result.configure(height=min(5,max(1,len(self.matches))))
        self.panel.pack(fill="x",padx=18,pady=(0,14))

    def typed(self,*_):
        self.pending=False
        if self.query.get().strip():
            self.search()
        else:
            self.panel.pack_forget()
            self.matches=[]
            self.opened=False

    def index_changed(self,*_):
        if self.opened:
            self.search()
            if self.pending and self.matches:
                self.app.root.after_idle(self.confirm_pending)

    def confirm_pending(self):
        if self.pending and self.matches:
            self.submit()

    def submit(self,event=None):
        a=self.app
        if not self.opened:
            self.search()
            return "break"
        if not self.matches:
            self.pending=bool(self.query.get().strip()) and a.chapter_loading
            self.entry.focus_force()
            return "break"
        title=self.matches[(self.result.curselection() or [0])[0]]
        self.cancel()
        a.chapter_text.set(title)
        a.jump_chapter()
        if a.screen_mode!="reading":
            a.select_screen_mode(False)
        else:
            a.save_progress()
        return "break"

    def cancel(self,event=None):
        self.pending=False
        self.query.trace_remove("write",self.query_trace)
        self.app.chapter_note.trace_remove("write",self.trace)
        self.app.tray_search=None
        self.win.destroy()
        return "break"


class Desktop:
    def __init__(self,app,default_theme,palettes,font_sizes,steps):
        self.default_theme=default_theme
        self.book_options=palettes,font_sizes,steps
        self.app=a=app
        self.root=r=a.root
        r.title("图显阅读器")
        r.configure(bg=BG)
        self.min_width=min(760,r.winfo_screenwidth()-40)
        self.min_height=min(600,r.winfo_screenheight()-100)
        r.minsize(self.min_width,self.min_height)
        ratio=min(1.45,r.winfo_screenwidth()*.86/W,(r.winfo_screenheight()-106)/H,
                  max(1.,r.winfo_fpixels("1i")/96))
        self.layout=a.desktop_layout
        saved=self.layout.get("window")
        if isinstance(saved,list) and len(saved)==4 and all(type(v)==int and abs(v)<100000 for v in saved):
            x,y,w,h=fit_window(saved,work_area(r,*saved),(self.min_width,self.min_height),round(52*ratio))
            r.geometry(f"{w}x{h}+{x}+{y}")
        else:
            r.geometry(f"{round(W*ratio)}x{round(H*ratio)}")
        self.restore_zoom=self.layout.get("maximized") is True
        r.bind("<Configure>",self.remember_window,add="+")
        r.bind("<Map>",self.mapped,add="+")
        offsets=self.layout.get("scroll")
        self.positions={m:v for m,*_ in MODES
            if isinstance(offsets,dict) and type(v:=offsets.get(m)) in (float,int) and 0<=v<=H*2}
        self.layout_mode=None
        self.cv=tk.Canvas(r,bd=0,highlightthickness=0,bg=BG,takefocus=1)
        self.cv.pack(fill="both",expand=True)
        # Sibling above the scrolling canvas and its native chapter widgets.
        self.bar=tk.Canvas(r,bd=0,highlightthickness=0,bg=BG,takefocus=0)
        self.foot=tk.Canvas(r,bd=0,highlightthickness=0,bg=BG,takefocus=0)
        self.band_photo=self.poster=None
        self.bar_photo=self.foot_photo=self.pin_photo=None
        self.body_skip=0
        self.pinned=False
        self.view=None
        self.state="pending"
        self.message=""
        self.card_page=0
        self.selection=-1
        self.targets=[]
        self.job=None
        self.board=self.picture=None
        self.scale=1
        self.ox=self.oy=0
        self.scroll_y=self.scroll_limit=0
        self.content_height=H
        self.footer_y=H-FOOTER_H//2
        self.scroll_drag=None
        self.canvas_mode=None
        self.chapter=ChapterSearch(self)
        self.resize_job=self.finish_job=None
        self.last_size=None
        self.fast_frame=False
        self.hints={}
        self.tip=tk.Label(r,bg="#273344",fg=WHITE,bd=0,takefocus=False)
        self.toast=tk.Label(r,bg="#173C36",fg=WHITE,bd=0,takefocus=False)
        self.toast_job=self.controls_job=None
        self.control_span=None
        self.preview_active=False
        self.scroll_hover=False
        self.tip_job=self.pin_job=self.scroll_job=None
        self.hot=None
        self.pin_visible=False
        self.pin_art=None
        self.cv.bind("<Configure>",self.resize)
        self.cv.bind("<Map>",lambda e:self.invalidate())
        self.cv.bind("<Unmap>",lambda e:self.release())
        self.drag_light = False
        self.bar.bind("<Button-1>",self.press)
        self.bar.bind("<Motion>",self.motion)
        self.bar.bind("<Leave>",self.leave)
        self.cv.bind("<Button-1>",self.press)
        self.cv.bind("<B1-Motion>",self.light_motion)
        self.cv.bind("<ButtonRelease-1>",self.light_release)
        self.cv.bind("<Motion>",self.motion)
        self.cv.bind("<Leave>",self.leave)
        self.foot.bind("<Button-1>",self.press)
        self.foot.bind("<B1-Motion>",self.light_motion)
        self.foot.bind("<ButtonRelease-1>",self.light_release)
        self.foot.bind("<Motion>",self.motion)
        self.foot.bind("<Leave>",self.leave)
        for widget in (self.cv,self.bar,self.foot,self.chapter.entry,self.chapter.hint):
            widget.bind("<MouseWheel>",self.wheel)
        for key,delta in (("Tab",1),("Shift-Tab",-1)):
            r.bind("<"+key+">",lambda e,d=delta:self.traverse(d))
        self.cv.bind("<Return>",self.activate)
        self.cv.bind("<space>",self.activate)
        r.bind("<Escape>",lambda e:self.back() if self.view else a.minimize_to_background())
        for i,(mode,*_) in enumerate(MODES,1):
            r.bind(f"<Control-Key-{i}>",lambda e,m=mode:self.mode(m))
        r.bind("<Control-comma>",lambda e:self.open_panel("settings"))
        for v in (a.full_theme,a.palette,a.flip,a.theme_flip,a.size,a.side,a.scroll_step,a.alerts,
                  a.reading_lyrics,a.reading_ai,a.fullscreen_lyrics,a.fullscreen_ai,
                  a.encoder_choice,a.delta,a.text_encoding,a.chapter_note,a.progress_mode):
            v.trace_add("write",self.invalidate if v is a.full_theme else self.invalidate_controls)
        a.note.trace_add("write",self.status)
        self.invalidate()

    def mapped(self,event):
        if event.widget is self.root and self.restore_zoom:
            self.restore_zoom=False
            self.root.state("zoomed")

    def remember_window(self,event):
        if event.widget is not self.root or not self.root.winfo_ismapped():return
        state=self.root.state()
        if state=="zoomed":
            self.layout["maximized"]=True
        elif state=="normal" and event.width>=self.min_width and event.height>=self.min_height:
            x,y=self.root.winfo_x(),self.root.winfo_y()
            if min(x,y)>-30000:
                self.layout.update(window=[x,y,event.width,event.height],maximized=False)

    def cancel_timer(self,name):
        job=getattr(self,name,None)
        if job is not None:
            self.root.after_cancel(job)
            setattr(self,name,None)

    def resize(self,event):
        # Throttle live resizing. A final high-quality pass follows the drag.
        if self.resize_job is None:
            self.resize_job=self.root.after(90,self.resize_frame)
        self.cancel_timer("finish_job")
        self.finish_job=self.root.after(155,self.finish_resize)

    def resize_frame(self):
        self.resize_job=None
        if not self.board or self.job:return
        w,h=self.cv.winfo_width(),self.cv.winfo_height()
        if self.last_size==(w,h):return
        if self.last_size and w==self.last_size[0]:
            height=H if self.view else control_layout(self.app.screen_mode,round(h/self.scale)+self.body_skip)[0]
            if height==self.content_height:
                self.scroll_limit=max(0,round((height-self.body_skip)*self.scale)-h)
                self.scroll_to(self.scroll_y)
                self.chapter.position()
                self.draw_scrollbar()
                self.last_size=(w,h)
                return
        self.paint(fast=True)

    def finish_resize(self):
        self.finish_job=None
        self.cancel_timer("resize_job")
        if self.fast_frame or self.last_size!=(self.cv.winfo_width(),self.cv.winfo_height()):
            self.invalidate()

    def release(self):
        self.toast.place_forget()
        self.preview_active=False
        for name in ("resize_job","finish_job","pin_job","tip_job","scroll_job","toast_job","controls_job"):
            self.cancel_timer(name)
        self.tip.place_forget()
        self.scroll_hover=False
        self.hot=self.pin_art=self.pin_fade=None
        self.pin_visible=False
        import bookshelf
        import theme_panel
        theme_panel.preview_art.cache_clear()
        bookshelf.thumbnail.cache_clear()
        self.chapter.hide()
        if self.job:
            self.root.after_cancel(self.job)
            self.job=None
        self.cv.delete("all")
        self.bar.delete("all")
        self.bar.place_forget()
        self.foot.delete("all")
        self.foot.place_forget()
        self.band_photo=self.poster=None
        self.foot_photo=self.pin_photo=None
        self.bar_photo=self.board=self.picture=self.p=None
        self.targets=[]
        self.app.thumb=self.app.image=None
        face.cache_clear()

    def saved(self,text):
        if self.app.closing or not self.cv.winfo_ismapped():return
        self.cancel_timer("toast_job")
        scale=self.scale
        self.toast.configure(text="✓  "+text,font=(FAMILY,-round(14*scale)),
                             padx=round(16*scale),pady=round(9*scale))
        self.toast.place(relx=.5,rely=1,y=-self.foot_height-round(12*scale),anchor="s")
        self.toast.lift()
        self.toast_job=self.root.after(1450,self.toast.place_forget)

    def invalidate_controls(self,*_):
        if self.view or not self.control_span or not self.board:
            self.invalidate()
        elif not self.job and not self.controls_job:
            self.controls_job=self.root.after_idle(self.repaint_controls)

    def repaint_controls(self):
        self.controls_job=None
        if self.job or not self.cv.winfo_ismapped():return
        if (self.view or self.layout_mode!=self.app.screen_mode or not self.control_span
                or self.last_size!=(self.cv.winfo_width(),self.cv.winfo_height())):
            self.invalidate()
            return
        # Rebuild only the settings cards. Keep the preview, toolbar and footer alive.
        first,last=self.control_span
        suffix=self.targets[last:]
        hints=self.hints
        self.targets=self.targets[:first]
        self.hints={k:v for k,v in hints.items() if k<first}
        top=386
        end=self.content_height-FOOTER_H
        self.p=Painter(h=end-top,top=top)
        getattr(self,"page_"+self.layout_mode)()
        new_end=len(self.targets)
        self.control_span=first,new_end
        self.targets.extend(suffix)
        self.hints.update({k+new_end-last:v for k,v in hints.items() if k>=last})
        y=round(top*self.scale)-self.board_top-round(self.body_skip*self.scale)
        patch=ImageTk.PhotoImage(self.p.im.resize((self.board.width(),self.board.height()-y),Image.Resampling.LANCZOS))
        self.p=None
        self.cv.tk.call(str(self.board),"copy",str(patch),"-to",0,y)
        self.dismiss_tip()
        self.hover(-1)
        self.selection=-1
        self.chapter.position()

    def invalidate(self,delay=0,*_):
        if self.app.closing or self.root.state() in ("withdrawn","iconic"):return
        if self.job:self.root.after_cancel(self.job)
        self.job=self.root.after(delay if isinstance(delay,int) else 1,self.paint)

    @property
    def fixed_end(self):
        return PREVIEW_Y+PREVIEW_H+28 if self.pinned else PREVIEW_Y

    @property
    def bar_height(self):
        return round(self.fixed_end*self.scale)

    @property
    def foot_height(self):
        return 0 if self.view else round(FOOTER_H*self.scale)

    @property
    def body_bottom(self):
        return self.cv.winfo_height()-self.foot_height

    def in_footer(self,y):
        return not self.view and y>=self.content_height-FOOTER_H

    def project(self,x,y):
        if self.in_footer(y):
            return round(self.ox+x*self.scale),self.body_bottom+round((y-self.content_height+FOOTER_H)*self.scale)
        dy = 0 if y<self.fixed_end else self.oy-self.body_skip*self.scale
        return round(self.ox+x*self.scale),round(dy+y*self.scale)

    def logical_point(self,e):
        x=(e.x-self.ox)/self.scale
        if getattr(e,"widget",None) is self.foot:
            y=self.content_height-FOOTER_H+e.y/self.scale
        else:
            y=e.y/self.scale if e.y<self.bar_height else (e.y-self.oy)/self.scale+self.body_skip
        return x,y

    def find(self,e):
        x,y=self.logical_point(e)
        return next((i for i,(l,t,w,h,_) in enumerate(self.targets) if l<=x<=l+w and t<=y<=t+h),-1)

    def press(self,e):
        self.dismiss_tip()
        self.cv.focus_set()
        x,y=self.logical_point(e)
        if self.scroll_limit and self.bar_height<=e.y<self.body_bottom and e.x >= self.cv.winfo_width()-12:
            self.draw_scrollbar()
            top,thumb,travel=self.scrollbar()
            self.scroll_drag=e.y-top if top<=e.y<=top+thumb else thumb/2
            self.light_motion(e)
            return
        if not self.view and getattr(e,"widget",None) is self.foot and 609 <= x <= 735 and abs(y-self.footer_y)<=16:
            self.drag_light=True
            self.light_motion(e)
            return
        i=self.find(e)
        self.selection=-1
        self.hover(-1)
        if i>=0:self.targets[i][-1]()

    def light_motion(self,e):
        if self.scroll_drag is not None:
            _,_,travel=self.scrollbar()
            self.scroll_to(round((e.y-self.bar_height-self.scroll_drag)*self.scroll_limit/travel))
        elif self.drag_light and not self.view:
            self.app.change_light(round(((e.x-self.ox)/self.scale-616)*100/112))
            self.draw_light()

    def light_release(self,e):
        if self.scroll_drag is not None:
            self.scroll_drag=None
            self.draw_scrollbar()
        if self.drag_light:
            self.light_motion(e)
            self.drag_light=False

    def edit_light(self):
        from tkinter import simpledialog
        mode="阅读亮度" if self.app.screen_mode=="reading" else "全屏、音乐和 AI 亮度"
        val=simpledialog.askinteger(mode,"设置亮度百分比（1–100）",initialvalue=self.app.brightness(),
                                    minvalue=1,maxvalue=100,parent=self.root)
        if val is not None:
            self.app.change_light(val)
            self.draw_light()

    def draw_light(self):
        self.foot.delete("light")
        if self.view or not self.board:return
        y=FOOTER_H//2
        def point(x,y):
            return round(x*self.scale),round(y*self.scale)
        v=self.app.brightness()
        x=616+112*v/100
        width=max(3,round(5*self.scale))
        for end,shade in ((728,"#D7DFEA"),(x,BLUE)):
            self.foot.create_line(*point(616,y),*point(end,y),
                                fill=shade,width=width,capstyle="round",tags="light")
        self.foot.create_oval(*point(x-7,y-7),*point(x+7,y+7),
                            fill=WHITE,outline=BLUE,width=max(1,round(1.5*self.scale)),tags="light")
        self.foot.create_text(*point(766,y),text=f"{v}%",fill=INK,
                            font=(FAMILY,-round(14*self.scale)),tags="light")

    def viewport(self,w,h):
        old_scale=self.scale
        self.scale=w/W
        self.body_skip=PREVIEW_H if not self.view and self.app.preview_visible is False else 0
        self.pinned=not self.view and not self.body_skip and self.app.preview_pinned is True
        if self.view:
            self.content_height=H
        else:
            self.content_height,_=control_layout(self.app.screen_mode,round(h/self.scale)+self.body_skip)
        self.footer_y=self.content_height-FOOTER_H//2
        height=round((self.content_height-self.body_skip)*self.scale)
        self.scroll_limit=max(0,height-h)
        mode=None if self.view else self.app.screen_mode
        if mode and (self.layout_mode!=mode or old_scale!=self.scale):
            self.scroll_y=round(self.positions.get(mode,0)*self.scale)
        self.layout_mode=mode
        self.scroll_y=min(self.scroll_y,self.scroll_limit)
        self.ox,self.oy=0,-self.scroll_y
        return w,height

    def scrollbar(self):
        h=max(1,self.body_bottom-self.bar_height)
        thumb=min(h,max(36,round(h*h/(h+self.scroll_limit))))
        travel=max(1,h-thumb)
        return self.bar_height+round(travel*self.scroll_y/max(1,self.scroll_limit)),thumb,travel

    def hide_scrollbar(self):
        self.scroll_job=None
        if self.scroll_drag is None and not self.scroll_hover:
            self.cv.delete("scrollbar")

    def draw_scrollbar(self):
        self.cancel_timer("scroll_job")
        self.cv.delete("scrollbar")
        if self.scroll_limit:
            top,thumb,_=self.scrollbar()
            width=max(4,round(5*self.scale))
            x=self.cv.winfo_width()-width
            self.scroll_job=self.root.after(900,self.hide_scrollbar)
            self.cv.create_line(x,top+4,x,top+thumb-4,fill="#909CAE",width=width,
                                capstyle="round",tags="scrollbar")

    def scroll_to(self,y):
        y=min(self.scroll_limit,max(0,y))
        if y==self.scroll_y:return
        self.dismiss_tip()
        self.cv.move("all",0,self.scroll_y-y)
        self.scroll_y,self.oy=y,-y
        if not self.view:
            self.positions[self.app.screen_mode]=round(y/self.scale,3)
            self.layout["scroll"]=self.positions.copy()
        self.chapter.position()
        self.draw_scrollbar()
        self.footer_shadow()
        self.sync_visibility()
        self.sync_pin()

    def footer_shadow(self):
        self.foot.delete("shade")
        if self.view or not self.scroll_y:return
        for i,c in enumerate(("#D5DCE6","#E3E8EF","#EFF2F7")):
            self.foot.create_rectangle(0,round(i*self.scale),self.cv.winfo_width(),
                                       round((i+1)*self.scale),fill=c,outline="",tags="shade")

    def reveal(self,top,bottom):
        if not self.scroll_limit or top<self.fixed_end or self.in_footer(top):return
        h=self.body_bottom
        start=round((top-self.body_skip)*self.scale)-self.bar_height
        end=round((bottom-self.body_skip)*self.scale)
        self.scroll_to(min(start,max(self.scroll_y,end-h)))

    def wheel(self,e):
        if not e.delta:return "break"
        a=self.app
        direction=1 if e.delta<0 else -1
        if not self.view and self.chapter.opened:
            self.chapter.step(direction)
            return "break"
        left,top=self.project(0,PREVIEW_Y)
        width=round(W*self.scale)
        if (not self.view and not self.body_skip and (self.pinned or e.y>=self.bar_height)
                and getattr(e,"widget",self.cv) in (self.cv,self.bar)
                and left<=e.x<left+width and top<=e.y<top+round(width/4)):
            if (a.screen_mode=="reading" and a.path and not a.screen_off and not a.standby
                    and not (self.scroll_limit and e.x>=self.cv.winfo_width()-12)):
                a.wheel(e)
                return "break"
        if self.scroll_limit:
            # A wheel detent is 120 on Windows. Preserve smaller touchpad deltas.
            step=max(1,round(60*self.scale*abs(e.delta)/120))
            self.scroll_to(self.scroll_y+direction*step)
        elif self.view=="library":
            self.card_step(direction)
        elif self.view=="shelf":
            import bookshelf
            last=max(0,(len(bookshelf.shelves(a.state))-1)//6)
            self.shelf_page=min(last,max(0,self.shelf_page+direction))
            self.invalidate()
        return "break"

    def sync_pin(self):
        if self.pin_art is None:return
        x,y=self.cv.winfo_pointerxy()
        self.show_pin_at(x-self.cv.winfo_rootx(),y-self.cv.winfo_rooty())

    def show_pin_at(self,x,y):
        if self.pin_art is None:return
        left,top=self.project(0,PREVIEW_Y)
        inside=(left<=x<left+round(W*self.scale) and
                max(self.bar_height if not self.pinned else 0,top)<=y<
                min(self.body_bottom,top+round(PREVIEW_H*self.scale)))
        self.show_pin(inside)

    def show_pin(self,visible):
        if self.pin_art is None or self.pin_visible==visible:return
        self.pin_fade=None
        self.pin_visible=visible
        self.cancel_timer("pin_job")
        canvas=self.bar if self.pinned else self.cv
        if visible:
            canvas.itemconfigure("pin",image=self.pin_photo,state="normal")
        else:
            self.pin_job=self.root.after(100,self.fade_pin,canvas,4)

    def fade_pin(self,canvas,step):
        self.pin_job=None
        if step==0:
            canvas.itemconfigure("pin",state="hidden",image=self.pin_photo)
            self.pin_fade=None
            return
        im=self.pin_art.copy()
        im.putalpha(im.getchannel("A").point(lambda a:a*step//5))
        self.pin_fade=ImageTk.PhotoImage(im)
        canvas.itemconfigure("pin",image=self.pin_fade)
        self.pin_job=self.root.after(32,self.fade_pin,canvas,step-1)

    def dismiss_tip(self):
        self.cancel_timer("tip_job")
        self.hot=None
        self.tip.place_forget()

    def show_tip(self,text):
        self.tip_job=None
        if not self.board or self.drag_light or self.scroll_drag is not None:return
        x,y=self.cv.winfo_pointerxy()
        x-=self.cv.winfo_rootx()
        y-=self.cv.winfo_rooty()
        if not (0<=x<self.cv.winfo_width() and 0<=y<self.cv.winfo_height()):return
        self.tip.configure(text=text,font=(FAMILY,-round(12*self.scale)),
                           padx=round(9*self.scale),pady=round(5*self.scale))
        w,h=self.tip.winfo_reqwidth(),self.tip.winfo_reqheight()
        x=max(4,min(x-w//2,self.cv.winfo_width()-w-4))
        y=y-h-12 if y>h+18 else y+round(22*self.scale)
        self.tip.place(x=x,y=y)
        self.tip.lift()

    def leave(self,e):
        self.dismiss_tip()
        self.hover(-1)
        self.show_pin(False)
        if self.scroll_hover:
            self.scroll_hover=False
            self.draw_scrollbar()

    def motion(self,e):
        x,y=self.logical_point(e)
        self.show_pin_at(e.x,e.y if e.widget is not self.foot else self.body_bottom+e.y)
        at_edge=bool(self.scroll_limit and e.widget is self.cv and e.x>=self.cv.winfo_width()-12)
        if at_edge!=self.scroll_hover:
            self.scroll_hover=at_edge
            self.draw_scrollbar()
        i=self.find(e)
        slider=e.widget is self.foot and 609<=x<=735 and abs(y-self.footer_y)<=16
        key=(i,slider)
        if key==self.hot:return
        self.dismiss_tip()
        self.hot=key
        self.hover(i)
        text="拖动调节小屏亮度" if slider else self.hints.get(i)
        if text:self.tip_job=self.root.after(530,self.show_tip,text)

    def hover(self,i,keyboard=False):
        for canvas in (self.cv,self.bar,self.foot):
            canvas.delete("ring")
            canvas.configure(cursor="hand2" if i>=0 and not keyboard else "")
        if i>=0:
            x,y,w,h,_=self.targets[i]
            x1,y1=self.project(x-1,y-1)
            x2,y2=self.project(x+w+1,y+h+1)
            canvas=self.bar if y<self.fixed_end else self.cv
            if self.in_footer(y):
                canvas=self.foot
                y1-=self.body_bottom
                y2-=self.body_bottom
            r=round(10*self.scale)
            pts=(x1+r,y1,x2-r,y1,x2,y1,x2,y1+r,x2,y2-r,x2,y2,x2-r,y2,x1+r,y2,x1,y2,x1,y2-r,x1,y1+r,x1,y1)
            canvas.create_polygon(pts,fill="",smooth=True,outline="#007AFF" if keyboard else "#8DC0FA",
                                   width=2 if keyboard else 1,tags="ring")

    def traverse(self,d):
        if self.targets:
            if self.selection<0 and d<0:self.selection=0
            self.cv.focus_set()
            self.selection=(self.selection+d)%len(self.targets)
            _,y,_,height,_=self.targets[self.selection]
            self.reveal(y-6,y+height+6)
            self.show_pin(self.targets[self.selection][-1]==self.toggle_pin)
            self.hover(self.selection,True)
        return "break"

    def activate(self,e):
        if 0<=self.selection<len(self.targets):
            self.targets[self.selection][-1]()
            return "break"

    def mode(self,m):
        self.app.tray_mode(m)

    def changed(self,mode):
        if self.view=="shelf":
            import bookshelf
            bookshelf.thumbnail.cache_clear()
        self.view=None
        if self.canvas_mode!=mode:
            self.scroll_y=0
        self.selection=-1
        if self.canvas_mode!=mode or self.state=="offline":
            self.app.image=self.app.thumb=None
            self.picture=None
            self.canvas_mode=mode
        self.state="pending"
        self.message=""
        self.invalidate()

    def open_panel(self,key):
        self.scroll_y=0
        self.selection=-1
        if key=="shelf":
            self.shelf_page=0
            self.shelf_message=""
        elif self.view=="shelf":
            import bookshelf
            bookshelf.thumbnail.cache_clear()
        self.view=key
        if key=="library":
            self.card_page=0
            self.app.read_card_themes(reuse=True)
        self.invalidate()

    def reset_position(self):
        if self.positions.pop(self.app.screen_mode,None) is not None:
            self.layout["scroll"]=self.positions.copy()
        self.scroll_y=0

    def home(self):
        self.reset_position()
        self.chapter.close()
        self.back()

    def back(self):
        self.open_panel(None)
        self.app.compose()

    def hit(self,x,y,w,h,action,hint=None):
        if hint:self.hints[len(self.targets)]=hint
        self.targets.append((x,y,w,h,action))

    def button(self,x,y,w,label,action,primary=False,icon=None):
        p=self.p
        p.box(x,y-18,w,36,10,BLUE if primary else WHITE,None if primary else HAIR)
        ink=WHITE if primary else INK
        if icon:p.icon(icon,x+20,y,18,ink)
        p.txt(x+w/2+(11 if icon else 0),y,label,14,ink,False,"m")
        if action:
            hints={"息屏":"关闭实体小屏显示，保留当前模式","亮屏":"恢复实体小屏显示",
                   "阅读排版":"调整字体、字间距和标点排版","跳转":"跳转到所选章节"}
            self.hit(x,y-18,w,36,action,hints.get(label))

    def row(self,y,key,label,color,sub=None):
        self.p.tile(62,y,key,color)
        self.p.txt(90,y-9 if sub else y,label,15,INK,True)
        if sub:self.p.txt(90,y+12,sub,12.5,SUB,limit=405)

    def choose(self,x,y,w,label,cmd):
        self.p.box(x,y-16,w,32,8,"#F0F2F6")
        self.p.txt(x+12,y,label,14,INK,limit=w-44)
        self.p.icon("down",x+w-16,y,15,SUB)
        self.hit(x,y-16,w,32,cmd)

    def switch(self,x,y,var,cmd,active=True):
        on=var.get()
        self.p.box(x,y-13,44,26,13,("#34C759" if on else "#D4D7DE") if active else "#E7E9EE")
        self.p.box(x+(21 if on else 3),y-10,20,20,10,WHITE)
        if active:
            def toggle():
                var.set(not var.get())
                cmd()
            self.hit(x-3,y-16,50,32,toggle)

    def segment(self,x,y,w,options,active,cmd,colors=None):
        p=self.p
        p.box(x,y-17,w,34,10,"#EAEDF2")
        step=(w-4)/len(options)
        for i,name in enumerate(options):
            xx=x+2+i*step
            if name==active:
                p.box(xx,y-14,step,30,8,"#D9DDE4")
                p.box(xx,y-15,step,29,8,WHITE)
            if colors:p.box(xx+9,y-6,12,12,6,colors[i],"#CCD0D5")
            p.txt(xx+step/2+(8 if colors else 0),y,name,13.5,INK if name==active else SUB,name==active,"m")
            self.hit(xx,y-15,step,30,lambda v=name:cmd(v))

    def setvar(self,var,value,cb):
        var.set(value)
        cb()

    def options(self,title,var,items,cb):
        ids={label:key for key,label in items}
        pick(self.root,title,ids,dict(items).get(var.get()),lambda label:self.setvar(var,ids[label],cb))



    def import_notice(self,text):
        if getattr(self,"notice_job",None):
            self.root.after_cancel(self.notice_job)
        self.notice_job=self.root.after(4500,self.import_notice,"") if text else None
        self.book_notice=text
        self.invalidate()

    def set_preview(self,visible):
        self.reset_position()
        self.app.preview_visible=visible
        self.app.preview_due=0
        self.app.setting_notice=True
        self.app.save_progress()
        self.invalidate()

    def toggle_pin(self):
        self.reset_position()
        self.app.preview_pinned=not self.app.preview_pinned
        self.app.setting_notice=True
        self.app.save_progress()
        self.invalidate()

    def toolbar(self):
        p,a=self.p,self.app
        p.logo(32,12)
        if self.view:
            p.txt(85,32,"图显阅读器",19,INK,True)
            self.hit(28,9,161,46,self.home,"返回主界面")
        else:
            p.txt(85,18,"图显阅读器",18,INK,True)
            self.hit(28,8,49,48,self.home,"回到页面顶部")
            self.hit(82,4,101,26,self.home)
            shown=a.preview_visible
            p.box(84,34,95,23,11,"#DCE4F1")
            p.box(84,32,95,23,11,WHITE,"#D6E4F7")
            p.txt(97,44,"隐藏预览" if shown else "展开预览",12.5,BLUE,True)
            p.icon("prev" if shown else "next",163,44,15,BLUE)
            self.hit(82,31,99,27,lambda:self.set_preview(not shown),"只切换电脑端预览，实体小屏保持显示")
        if getattr(self,"book_notice",""):
            p.txt(310,32,self.book_notice,13,"#167A55",limit=170)
        for x,label,k,cmd in ((537,"书架","book",lambda:self.open_panel("shelf")),
                              (633,"主题库","layers",lambda:self.open_panel("library")),
                              (740,"快捷键","key",a.edit_hotkeys),
                              (846,"设置","settings",lambda:self.open_panel("settings"))):
            current=(self.view=="shelf" and k=="book") or (self.view=="settings" and k=="settings") or (self.view in ("library","movies") and k=="layers")
            if current:p.box(x-14,14,86,36,10,"#E6EFFD")
            p.icon(k,x,32,20,BLUE if current else "#495467")
            p.txt(x+17,32,label,14,BLUE if current else "#323D4E")
            self.hit(x-14,14,86,36,cmd,{"书架":"管理图书与阅读进度","主题库":"管理本地和 SD 卡主题","快捷键":"修改全局快捷键","设置":"偏好设置  Ctrl + ,"}[label])

    def control_cards(self,mode):
        _,cards=control_layout(mode,self.content_height)
        for y,height,count in cards:
            self.p.card(32,y,876,height,count)
            step=height//count
            yield tuple(y+step*i+step//2 for i in range(count))

    def modes(self):
        p,a=self.p,self.app
        p.box(32,327,876,48,14,"#E7EAF0")
        for i,(mode,name,icon) in enumerate(MODES):
            x=36+i*217
            active=mode==a.screen_mode
            if active:
                p.box(x,332,217,41,11,"#D3D9E3")
                p.box(x,331,217,40,11,WHITE,"#DFE4EC")
            elif i and MODES[i-1][0]!=a.screen_mode:
                p.box(x,342,1,18,0,"#D4D9E1")
            color=BLUE if active else "#515C6D"
            p.icon(icon,x+70,351,21,color)
            p.txt(x+91,351,name,15,color,active)
            self.hit(x,331,217,40,lambda m=mode:self.mode(m),f"{name}  Ctrl + {i+1}")

    def paint(self,fast=False):
        self.cancel_timer("job")
        self.cancel_timer("controls_job")
        self.control_span=None
        self.fast_frame=fast
        resample=Image.Resampling.BILINEAR if fast else Image.Resampling.LANCZOS
        a=self.app
        if a.closing or not self.cv.winfo_ismapped():return
        w,h=self.cv.winfo_width(),self.cv.winfo_height()
        self.last_size=(w,h)
        size=self.viewport(w,h)
        if self.scale<.3:return
        # Keep room for the chapter field and a result when both bars are fixed.
        minimum=max(self.min_height,self.bar_height+self.foot_height+round(112*self.scale))
        if self.root.minsize()!=(self.min_width,minimum):
            self.root.minsize(self.min_width,minimum)
        self.dismiss_tip()
        self.cancel_timer("pin_job")
        self.cancel_timer("scroll_job")
        self.pin_art=self.pin_fade=None
        self.pin_visible=False
        self.hints.clear()
        self.targets=[]
        self.p=p=Painter(h=self.content_height)
        self.toolbar()
        if self.view:
            self.management()
        else:
            mode=a.screen_mode
            p.box(0,PREVIEW_Y,W,PREVIEW_H,0,"#151D2C")
            source=a.theme_source() if mode=="fullscreen" else None
            label=("独立动画" if source and source[0] in ("sd","loop") else
                   "打开一本 TXT 或 EPUB 开始阅读" if mode=="reading" and not a.path else
                   "等待小屏连接" if self.state=="offline" else "正在载入预览…")
            if a.screen_off:
                label="小屏已息屏" if a.parked else "正在等待小屏息屏"
            p.txt(470,186,label,16,"#CCD3E0",False,"m")
            if not self.body_skip and not a.screen_off and not a.standby and mode=="fullscreen" and a.full_theme.get() in a.movies:
                self.movie_poster(a.movies[a.full_theme.get()],PREVIEW_Y,wide=True)
            p.txt(907,312,"1920 × 480",12.5,SUB,False,"r")
            self.modes()
            first=len(self.targets)
            getattr(self,"page_"+mode)()
            self.control_span=first,len(self.targets)
            y=self.footer_y
            p.box(0,y-FOOTER_H//2,W,FOOTER_H,0,"#FCFDFE")
            p.rule(0,y-FOOTER_H//2,W)
            hint=a.hotkey_pair[2]
            p.txt(34,y,"切换模式",13,SUB)
            n=min(136,max(40,len(hint)*8+18))
            p.box(99,y-11,n,22,6,WHITE,"#DDE2EA")
            p.txt(99+n/2,y,hint,12,SUB,True,"m",n-6)
            self.hit(96,y-15,n+6,30,a.switch_theme,"切换显示模式")
            if mode=="reading":
                p.txt(118+n,y,"翻页   "+a.hotkey_pair[0]+"  /  "+a.hotkey_pair[1],13,SUB,limit=245)
                p.txt(440,y,"Ctrl + G   跳转章节",13,SUB)
            else:
                p.txt(118+n,y,"Ctrl + 1 – 4   直达各模式",13,SUB)
            reconnect=self.state=="offline"
            p.icon("rotate" if reconnect else "share",736,312,15,BLUE)
            p.txt(804,312,"重新连接" if reconnect else "导出预览",12.5,BLUE,False,"r")
            self.hit(723,300,88,24,a.retry_sd if reconnect else a.export_page,
                     "重新连接小屏" if reconnect else "将当前预览保存为图片")
            p.icon("sun",594,y,20,"#526178")
            self.hit(740,y-16,52,32,self.edit_light,"点击输入亮度百分比")
            self.button(805,y,103,"亮屏" if a.screen_off else "息屏",
                        a.toggle_power,a.screen_off,"screen")
        self.cv.delete("all")
        self.bar.delete("all")
        split=self.bar_height
        # Leave a hole in the backing store for the live photo, including
        # the pinned layout. Keep the loading poster only until the first frame.
        show=not self.view and not self.body_skip
        self.band_photo=self.poster=self.picture=None
        head=round(PREVIEW_Y*self.scale)
        bottom=head+round(w/4)
        self.board_top=bottom if show and not self.pinned else split
        cut=(PREVIEW_Y+PREVIEW_H if show and not self.pinned else self.fixed_end+self.body_skip)*2
        if show and (a.image is None or a.screen_off):
            poster=p.im.crop((0,PREVIEW_Y*2,W*2,(PREVIEW_Y+PREVIEW_H)*2))
            self.poster=ImageTk.PhotoImage(poster.resize((w,bottom-head),resample))
            canvas=self.bar if self.pinned else self.cv
            canvas.create_image(*self.project(0,PREVIEW_Y),image=self.poster,anchor="nw",tags="poster")
        if self.pinned:
            band=p.im.crop((0,(PREVIEW_Y+PREVIEW_H)*2,W*2,self.fixed_end*2))
            self.band_photo=ImageTk.PhotoImage(band.resize((w,split-bottom),resample))
            self.bar.create_image(0,bottom,image=self.band_photo,anchor="nw")
        # Native widgets scroll with the body, behind the two fixed siblings.
        self.foot.delete("all")
        self.foot_photo=self.pin_photo=None
        end=p.im.height
        if self.view:
            self.foot.place_forget()
        else:
            end-=FOOTER_H*2
            footer=p.im.crop((0,end,W*2,p.im.height))
            self.foot_photo=ImageTk.PhotoImage(footer.resize((w,self.foot_height),resample))
            self.foot.create_image(0,0,image=self.foot_photo,anchor="nw")
            self.foot.place(x=0,rely=1,anchor="sw",relwidth=1,height=self.foot_height)
        top=p.im.crop((0,0,W*2,PREVIEW_Y*2))
        body=p.im.crop((0,cut,W*2,end))
        self.p=None
        self.bar_photo=ImageTk.PhotoImage(top.resize((w,head),resample))
        self.board=ImageTk.PhotoImage(body.resize((w,size[1]-self.board_top-self.foot_height),resample))
        self.bar.create_image(0,0,image=self.bar_photo,anchor="nw")
        self.bar.place(x=0,y=0,width=w,height=split)
        self.cv.create_image(self.ox,self.oy+self.board_top,image=self.board,anchor="nw")
        self.selection=-1
        self.cv.configure(cursor="")
        self.bar.configure(cursor="")
        self.status()
        self.draw_light()
        if not self.view and not self.body_skip:
            self.draw_pin()
        self.sync_visibility()
        self.preview()
        self.chapter.position()
        self.footer_shadow()
        if self.scroll_hover or self.scroll_drag is not None:self.draw_scrollbar()
        self.sync_pin()

    def connected(self,state,message=""):
        if self.state==state and self.message==message:return
        changed=(state=="offline") != (self.state=="offline")
        self.state=state
        self.message=message
        if state=="offline":
            self.app.image=self.picture=None
        if changed:self.invalidate()
        self.status()

    def status(self,*_):
        if not self.board or self.app.closing:return
        a=self.app
        self.cv.delete("status")
        self.bar.delete("status")
        color,label={"online":("#26B45A","已连接"),"offline":("#F18223","等待连接"),
                     "pending":("#8893A5","连接中" if a.autosend else "未连接")}[self.state]
        def live(x,y,s,clr,n=13):
            canvas=self.bar if y<self.fixed_end else self.cv
            canvas.create_text(*self.project(x,y),anchor="w",text=s,fill=clr,
                                font=(FAMILY,-round(n*self.scale)),tags="status")
        self.bar.create_oval(*self.project(205,28),*self.project(213,36),fill=color,outline="",tags="status")
        live(220,32,label,SUB)
        msg=a.note.get()
        if self.view in ("library","movies"):
            return
        if self.view:
            if self.state=="offline" or msg.startswith(("SD 卡","小屏","正在读取小屏","已识别","未找到","读取失败","已导出","请先")):
                live(33,710,msg[:48],SUB)
            return
        if self.state=="online" and (msg.startswith(("全屏 · ","小屏硬解","H.264","黑胶唱片","AI 任务监控","电脑本地","实时数据")) or not msg):
            msg=self.message
        if a.hotkey_error:msg=a.hotkey_error
        msg=msg.replace("\n"," ")
        if len(msg)>43:msg=msg[:42]+"…"
        live(33,312,msg,SUB if self.state!="offline" else "#BB5410")

    def draw_pin(self):
        # Separate overlay so live frames can be replaced without rebuilding the button.
        canvas=self.bar if self.pinned else self.cv
        p=Painter(PIN_SIZE,PIN_SIZE,transparent=True)
        p.box(0,0,PIN_SIZE-.5,PIN_SIZE-.5,10,BLUE if self.pinned else "#1A2436CE",
              "#92C9FF" if self.pinned else "#FFFFFF75")
        p.icon("pin",PIN_SIZE/2,PIN_SIZE/2,18,WHITE)
        side=round(PIN_SIZE*self.scale)
        self.pin_art=p.im.resize((side,side),Image.Resampling.LANCZOS)
        self.pin_photo=ImageTk.PhotoImage(self.pin_art)
        canvas.create_image(*self.project(PIN_X,PIN_Y),anchor="nw",image=self.pin_photo,tags="pin",state="hidden")
        self.hit(PIN_X,PIN_Y,PIN_SIZE,PIN_SIZE,self.toggle_pin,
                 "取消固定，预览随页面滚动" if self.pinned else "固定预览，滚动时保持可见")

    def preview_in_view(self):
        if self.view or self.body_skip or not self.app.preview_visible:return False
        if not self.board:return True
        return self.pinned or self.project(0,PREVIEW_Y+PREVIEW_H)[1]>self.bar_height

    def sync_visibility(self):
        active=self.preview_in_view()
        if active==self.preview_active:return
        self.preview_active=active
        self.app.preview_due=0
        if active and self.board and self.app.image is None and self.poster is None:
            self.invalidate()
        if not active:
            import theme_panel
            self.cv.delete("preview")
            self.bar.delete("preview")
            self.picture=self.app.image=self.app.preview_dial=None
            theme_panel.preview_art.cache_clear()

    def preview(self,pane=None,origin=0):
        if not self.board or not self.preview_in_view():return
        a=self.app
        canvas=self.bar if self.pinned else self.cv
        if a.image is None or a.screen_off:
            canvas.delete("preview")
            self.picture=None
            return
        if self.poster is not None:
            canvas.delete("poster")
            self.poster=None
        width=round(W*self.scale)
        size=width,round(width/4)
        method=Image.Resampling.BILINEAR if self.fast_frame else Image.Resampling.BICUBIC
        picture=getattr(self,"picture",None)
        if pane is not None and picture and picture.width()==width:
            start=round(origin*width/1920)
            end=round((origin+pane.width)*width/1920)
            patch=ImageTk.PhotoImage(pane.resize((end-start,size[1]),method))
            canvas.tk.call(str(self.picture),"copy",str(patch),"-to",start,0)
            return
        im=a.image.resize(size,method)
        if im.mode!="RGB":im=im.convert("RGB")
        if (picture and picture.width()==width and picture.height()==size[1]
                and canvas.find_withtag("preview")):
            self.picture.paste(im)
            return
        canvas.delete("preview")
        self.picture=ImageTk.PhotoImage(im)
        canvas.create_image(*self.project(0,PREVIEW_Y),anchor="nw",image=self.picture,tags="preview")
        canvas.tag_raise("pin")
        canvas.tag_raise("ring")
        self.cv.tag_raise("scrollbar")

    def title(self,y,title):
        self.p.txt(33,y,title,16,INK,True)

    def header(self,y,full):
        a=self.app
        words,ai=((a.fullscreen_lyrics,a.fullscreen_ai) if full else (a.reading_lyrics,a.reading_ai))
        self.row(y,"caption","顶部信息","#8D61E6")
        def change(item):
            words.set(item=="歌词")
            ai.set(item=="AI 状态")
            a.change_header(full,ai.get())
        self.segment(620,y,268,("关闭","歌词","AI 状态"),
                     "歌词" if words.get() else "AI 状态" if ai.get() else "关闭",change)

    def transmission(self,y):
        a=self.app
        self.row(y,"data","画面传输","#347FF5","分层硬解节省内存，帧间差分节省 USB 带宽")
        self.choose(650,y,238,dict(DELTA)[a.delta.get()],lambda:self.options("画面传输",a.delta,DELTA,a.change_delta))

    def themes(self):
        a=self.app
        pick(self.root,"搜索并切换全屏主题",a.theme_names,a.full_theme.get(),
             lambda v:self.setvar(a.full_theme,v,a.select_full_theme),True)

    def page_fullscreen(self):
        a=self.app
        src=a.theme_source()
        standalone=src and src[0] in ("sd","loop")
        (theme,info,manage),(flip,transfer)=self.control_cards("fullscreen")
        self.row(theme,"palette","全屏主题","#4088F7")
        self.choose(484,theme,404,a.full_theme.get(),self.themes)
        if standalone:
            self.row(info,"sd","独立动画","#8D61E6","切回监控主题可查看实时数据")
            self.button(740,info,148,"返回内置监控",self.builtin)
        elif src:
            self.row(info,"spark","显示 AI 状态","#8D61E6","切换至内置魅蓝主题可使用歌词")
            self.switch(844,info,a.fullscreen_ai,lambda:a.change_header(True,True))
        else:self.header(info,True)
        self.row(manage,"layers","主题管理","#5481DB","管理本地主题、动画与 SD 卡")
        if not standalone:self.button(613,manage,130,"编辑布局",self.edit_layout)
        self.button(758,manage,130,"打开主题库",lambda:self.open_panel("library"))
        self.row(flip,"rotate","翻转 180°","#FF9641",
                 "卡内视频方向由文件决定" if src and src[0]=="sd" else "与音乐和 AI 模式共用")
        self.switch(844,flip,a.theme_flip,a.apply_theme_flip,not src or src[0]!="sd")
        self.transmission(transfer)

    def edit_layout(self):
        from theme_editor import open_editor
        open_editor(self.app)

    def mouse_menu(self):
        from edge_mouse import EDGES
        pick(self.root,"边缘停留半秒进入，右键或 Esc 返回",
             EDGES,self.app.edge,self.app.configure_edge)

    def builtin(self):
        self.setvar(self.app.full_theme,self.default_theme,self.app.select_full_theme)

    def chapters(self):
        a=self.app
        if not a.path:
            a.open_dialog()
            return
        if a.fullscreen:self.mode("reading")
        elif self.view:self.back()
        self.root.after_idle(self.chapter.focus)

    def chapter_rules(self):
        a=self.app
        pick(self.root,"本书的章节识别规则",chapters.RULES.values(),chapters.RULES[a.chapter_mode],
             lambda name:a.set_chapter_mode(next(k for k,v in chapters.RULES.items() if v==name)))

    def page_reading(self):
        PALETTES,FONT_SIZES,SCROLL_STEPS=self.book_options
        a,p=self.app,self.p
        p.card(32,392,876,73)
        if not a.path:self.row(433,"book","未打开书籍","#FF922F","可直接拖入 TXT / EPUB")
        if a.path:
            p.tile(62,429,"book","#FF922F")
            p.txt(90,418,a.path.stem,15,INK,True,limit=252)
            p.txt(90,442,a.chapter_note.get() or "正在读取章节",13,SUB,limit=252)
            p.box(359,411,228,36,10,"#F0F2F6")
            p.icon("search",375,429,16,SUB)
            p.icon("down",570,429,16,SUB)
            self.hit(359,411,195,36,self.chapter.focus)
            self.hit(554,411,33,36,self.chapter.toggle)
            self.button(597,429,73,"跳转",self.chapter.submit)
        else:
            self.button(570,429,100,"打开书籍",a.open_dialog)
        self.button(683,429,96,"向前翻",a.previous if a.path else None,icon="prev")
        self.button(792,429,96,"向后翻",a.next if a.path else None,True,"next")
        (size,palette),(side,header,encoding)=self.control_cards("reading")
        def number(v,values,title,unit,cb):
            self.options(title,v,[(str(n),f"{n} {unit}") for n in values],cb)
        self.row(size,"caption","正文字号","#477DF5")
        self.choose(187,size,118,a.size.get()+" px",lambda:number(a.size,FONT_SIZES,"正文字号","px",a.settings_changed))
        p.txt(361,size,"每次滚动",15,INK,True)
        self.choose(449,size,112,a.scroll_step.get()+" 行",lambda:number(a.scroll_step,SCROLL_STEPS,"每次滚动","行",a.save_settings))
        self.button(740,size,148,"阅读排版",lambda:self.open_panel("typography"),icon="settings")
        self.row(palette,"palette","阅读配色","#FE963B")
        colors=("白色","羊皮纸","护眼绿","黑色")
        self.segment(449,palette,439,colors,a.palette.get(),lambda v:self.setvar(a.palette,v,a.settings_changed),
                     [PALETTES[c][0] for c in colors])
        self.row(side,"screen","小说位置","#3583F2")
        self.segment(245,side,181,("左侧","右侧"),a.side.get(),lambda v:self.setvar(a.side,v,a.settings_changed))
        p.txt(738,side,"翻转 180°",14)
        self.switch(844,side,a.flip,a.settings_changed)
        self.header(header,False)
        self.row(encoding,"data","文字编码","#32A595")
        self.choose(245,encoding,181,a.text_encoding.get(),lambda:self.options("文字编码",a.text_encoding,[(n,n) for n in ENC],a.encoding_changed))
        p.txt(561,encoding,"章节识别",15,INK,True)
        if a.path and a.path.suffix.lower()==".txt":
            if a.chapter_mode=="auto":
                label="自动识别中…" if a.chapter_loading else "自动 · "+chapters.LABELS[a.chapter_rule]
            else:
                label=chapters.RULES[a.chapter_mode]
            self.choose(665,encoding,223,label,self.chapter_rules)
        else:
            p.txt(886,encoding,"EPUB 目录" if a.path else "打开 TXT 后可选",14,SUB,False,"r")

    def page_music(self):
        p,a=self.p,self.app
        lyrics=a.full_player.lyrics
        track=lyrics.selected()
        source=track.source if track else "通用"
        delay=lyrics.offset(source)
        (player,local,adjust),(cloud,encoder,flip,sd)=self.control_cards("music")
        text="洛雪本机 API、酷我、网易云和 Windows 音乐会话"
        if track:
            timing=("手动对时" if track.manual else "进度估算") if track.estimated else "播放器进度"
            text=timing+("   ·   已载入同步歌词" if track.lines else "   ·   暂无时间轴歌词")
        self.row(player,"music",("已识别   "+source) if track else "自动识别播放器","#F24468",text)
        if track and track.estimated:
            self.button(761,player,126,"手动对时",a.align_clock)
        self.row(local,"caption","本地歌词","#46A982","从指定文件夹读取 LRC 歌词")
        self.button(731,local,156,"选择 LRC 目录",a.lyric_directory)
        self.row(adjust,"settings","歌词校准","#407AFF",source+"   ·   按播放器记忆")
        for x,label,step in ((408,"提前 0.5", -500),(497,"提前 0.1",-100),
                             (684,"延后 0.1",100),(773,"延后 0.5",500),(860,"归零",0)):
            self.button(x-39,adjust,78 if step else 65,label,lambda d=step:a.adjust_lyrics(source,d))
        p.txt(591,adjust,(f"{delay/1000:+.1f} s" if delay else "0.0 s"),15,BLUE,True,"m")
        self.row(cloud,"layers","网易云自动补词","#E95B57","本地歌词优先，缺失时用歌曲 ID 向网易云请求")
        self.button(763,cloud,124,"已开启" if lyrics.cloud_enabled else "已关闭",a.toggle_cloud_lyrics,lyrics.cloud_enabled)
        self.row(encoder,"disc","唱片编码","#745AE5")
        self.choose(558,encoder,330,dict(VIDEO)[a.backend],lambda:self.options("唱片编码",a.encoder_choice,VIDEO,a.change_encoder))
        self.row(flip,"rotate","翻转 180°","#FF9641","与全屏和 AI 模式共用")
        self.switch(844,flip,a.theme_flip,a.apply_theme_flip)
        self.row(sd,"sd","保存唱片到 SD 卡","#3A90EF","保存后独立播放循环动画，不含实时歌词")
        self.button(737,sd,150,"保存并播放",a.save_turn)

    def page_ai(self):
        a=self.app
        (status,alerts),(full_row,read_row,flip)=self.control_cards("ai")
        self.row(status,"spark","Codex  与  Antigravity","#8B62E4","仅在本机读取任务状态与时间")
        self.button(753,status,135,"查看最近状态",a.show_status)
        self.row(alerts,"alert","托盘任务提醒","#38B773")
        self.switch(844,alerts,a.alerts,a.toggle_alerts)
        for y,title,var,full in [(full_row,"全屏监控",a.fullscreen_ai,True),(read_row,"小说阅读",a.reading_ai,False)]:
            self.row(y,"caption",title+"中显示 AI 状态","#347EF7","开启后关闭对应模式的歌词")
            self.switch(844,y,var,lambda f=full:a.change_header(f,True))
        self.row(flip,"rotate","翻转 180°","#FF9641","与全屏和音乐模式共用")
        self.switch(844,flip,a.theme_flip,a.apply_theme_flip)

    def open_shelf_book(self,path):
        from tkinter import messagebox
        a=self.app
        old=a.text_encoding.get()
        record=a.state.get(str(path),{})
        codec=record.get("encoding") if isinstance(record,dict) else None
        a.text_encoding.set({"gb18030":"GB18030","utf-16":"UTF-16","utf-8-sig":"UTF-8"}.get(codec,"自动编码"))
        try:
            a.open_book(path)
            a.save_progress()
        except (OSError,ValueError) as exc:
            a.text_encoding.set(old)
            messagebox.showwarning("打开书籍失败",str(exc),parent=self.root)

    def manage_book(self,path,relocate=False):
        from tkinter import filedialog,messagebox
        a=self.app
        page=getattr(self,"shelf_page",0)
        try:
            if relocate:
                suffix=path.suffix.lower()
                new=filedialog.askopenfilename(parent=self.root,title="重新定位 · "+path.name,
                        filetypes=[(suffix[1:].upper()+" 书籍","*"+suffix)])
                if not new or not a.relocate_book(path,Path(new)):
                    return
                self.shelf_message="已重新定位，阅读记录已转移。"
            else:
                hint="正在阅读这本书，移除后将返回全屏模式。\n" if path==a.path and not a.fullscreen else ""
                if not messagebox.askyesno("从书架移除",
                        f"移除《{path.stem}》？\n{path}\n\n{hint}"
                        "将清除这本书的进度、翻页历史和章节设置。原文件和书库副本均保留。",
                        default="no",parent=self.root,icon="warning") or a.closing:
                    return
                a.remove_book(path)
                self.shelf_message="已从书架移除，原文件已保留。"
        except (OSError,ValueError,OverflowError) as error:
            messagebox.showwarning("重新定位失败" if relocate else "移除失败",str(error),parent=self.root)
            self.invalidate()
            return
        self.view="shelf"
        self.shelf_page=page
        self.selection=-1
        self.invalidate()

    def shelf(self):
        import bookshelf
        from hashlib import sha256
        a,p=self.app,self.p
        paths=bookshelf.shelves(a.state)
        page=min(getattr(self,"shelf_page",0),max(0,(len(paths)-1)//6))
        def turn(d):
            self.shelf_page=page+d
            self.invalidate()
        p.txt(32,110,"本地书架",26,INK,True)
        self.shelf_page=page
        p.txt(33,150,f"{len(paths)} 本   ·   按最近阅读排序",14,SUB)
        p.txt(906,150,getattr(self,"shelf_message","") or "拖入 TXT / EPUB 保存到书架，点击书籍开始阅读",13,"#167A55",False,"r",limit=575)
        self.button(783,111,125,"返回预览",self.back)
        if paths:
            self.button(637,111,134,"打开书籍",a.open_dialog,True,"open")
        if not paths:
            p.card(32,182,876,423)
            p.icon("book",470,322,54,BLUE)
            p.txt(470,387,"拖入书籍可保存副本，原文件可自由移动",16,SUB,False,"m")
            self.button(398,448,144,"打开书籍",a.open_dialog,True,"open")
            return
        for i,item in enumerate(paths[page*6:page*6+6]):
            path=Path(item)
            x,y=32+(i%2)*446,178+(i//2)*151
            p.card(x,y,430,135)
            try:
                meta=path.stat() if path.is_file() else None
            except (ValueError,OSError):
                meta=None
            pct=bookshelf.progress(a.state,path,meta)
            cover=bookshelf.thumbnail(path,meta.st_mtime_ns) if meta else None
            name=path.stem
            if cover:
                mask=Image.new("L",cover.size)
                ImageDraw.Draw(mask).rounded_rectangle((0,0,143,195),radius=10,fill=255)
                p.im.paste(cover,(2*x+38,2*y+36),mask)
            else:
                shade=("#265266","#715039","#42548E","#396656","#7B455B")[sha256(name.encode()).digest()[0]%5]
                p.box(x+19,y+18,72,98,6,shade)
                p.box(x+24,y+18,1,98,0,"#B6C5D4")
                p.txt(x+32,y+39,name[:4],12.5,WHITE,True,limit=55)
                p.txt(x+32,y+58,name[4:8],12.5,WHITE,True,limit=55)
                p.txt(x+32,y+101,path.suffix[1:].upper(),10,WHITE)
            p.txt(x+110,y+30,name,16,INK,True,limit=238)
            p.txt(x+391,y+30,"移除",13,"#BA4141",False,"m")
            self.hit(x+363,y+14,55,32,lambda v=path:self.manage_book(v))
            location="本地书库  ·  "+path.suffix[1:].upper() if path.parent.parent.name=="Library" else str(path.parent)
            p.txt(x+110,y+55,location,12,SUB,limit=296)
            state="文件已移动或删除" if not meta else "上次阅读" if path==a.path else "继续阅读" if pct is not None else "开始阅读"
            p.txt(x+110,y+86,state,13,BLUE if meta else "#BF613B",True)
            if not meta:
                p.txt(x+408,y+85,"重新定位",14,BLUE,True,"r")
                self.hit(x+328,y+69,88,31,lambda v=path:self.manage_book(v,True))
            elif pct is not None:
                p.txt(x+408,y+86,"已读完" if pct>=1 else f"{min(99.9,pct*100):.1f}%",13,SUB,False,"r")
            p.box(x+110,y+103,298,4,2,"#E9EEF5")
            if pct:
                p.box(x+110,y+103,max(4,round(298*pct)),4,2,BLUE)
            if meta:
                self.hit(x,y,430,135,lambda v=path:self.open_shelf_book(v))
        if page:
            self.button(32,657,102,"上一页",lambda:turn(-1))
        if (page+1)*6<len(paths):
            self.button(806,657,102,"下一页",lambda:turn(1))
        p.txt(470,657,f"{page+1}  /  {(len(paths)+5)//6}",14,SUB,False,"m")

    def typography(self):
        import reading_tools as rt
        a,p=self.app,self.p
        style=a.style
        p.txt(32,111,"阅读排版",26,INK,True)
        p.txt(167,113,"修改后立即应用到小屏",14,SUB)
        self.button(783,111,125,"返回预览",self.back)
        def choose(key,options,label,unit=""):
            names={str(v)+unit:v for v in options}
            pick(self.root,label,names,str(getattr(style,key))+unit,lambda n:a.change_layout(**{key:names[n]}))
        def flag(x,y,key):
            var=tk.BooleanVar(value=getattr(style,key))
            self.switch(x,y,var,lambda:a.change_layout(**{key:var.get()}))
        p.card(32,156,876,136)
        p.txt(54,199,"排版预览",16,INK,True)
        p.txt(54,228,f"{a.layout_size} px   ·   {a.palette.get()}",14,SUB)
        p.txt(54,253,"阅读加强" if style.enhanced else "默认排版",13,BLUE if style.enhanced else SUB)
        sample=a.type_sample().resize((1280,232),Image.Resampling.LANCZOS)
        mask=Image.new("L",sample.size)
        ImageDraw.Draw(mask).rounded_rectangle((0,0,1279,231),radius=20,fill=255)
        p.im.paste(sample,(512,332),mask)
        self.title(313,"文字")
        p.txt(486,313,"内容与进度",16,INK,True)
        p.card(32,338,423,287,4)
        p.card(485,338,423,287,4)
        for i,(key,label,opts,unit) in enumerate((("family","字体",tuple(rt.FAMILIES),""),
                  ("bold","加粗",(),""),("spacing","字间距",rt.GAPS," px"),("height","行距",rt.HEIGHTS,"%"))):
            y=374+i*72
            p.txt(54,y,label,15,INK,True)
            if opts:
                self.choose(249,y,186,str(getattr(style,key))+unit,
                            lambda k=key,o=opts,l=label,u=unit:choose(k,o,l,u))
            else:
                flag(389,y,key)
        for i,(key,title,sub) in enumerate((("enhanced","阅读加强","紧凑标点，均衡行尾留白"),
                    ("smart","智能排版","段首缩进两字，去除多余空行"),
                    ("clean","小说净化","过滤网址、常见广告及同号重复正文"))):
            y=374+72*i
            p.txt(506,y-11,title,15,INK,True)
            p.txt(506,y+14,sub,13,SUB,limit=309)
            flag(843,y,key)
        mode=a.progress_mode.get()
        hint={"整书":"从书首到书末","章节":"每章重新计进度","隐藏":"不显示进度线"}[mode]
        if mode=="章节" and a.path and not a.chapter_loading and not a.bounds:
            hint="未识别到章节"
        p.txt(506,579,"阅读进度线",15,INK,True)
        p.txt(506,604,hint,13,SUB,limit=140)
        self.segment(652,590,235,("整书","章节","隐藏"),mode,
                     lambda v:self.setvar(a.progress_mode,v,a.progress_changed))
        p.txt(34,657,"排版和净化只影响阅读显示，原书文件保持不变。",13,SUB)
        if style.clean and a.chapter_loading:
            p.txt(886,657,"正在比对章节…",13,BLUE,False,"r")
        elif style.clean and a.skips:
            p.txt(886,657,f"已隐藏 {len(a.skips)} 个重复章节",13,BLUE,False,"r")

    def card_step(self,direction):
        card=self.app.card_inventory
        if card and self.app.card_job is None:
            self.card_page=max(0,min(self.card_page+direction,(len(card.files)-1)//5))
            self.selection=-1
            self.invalidate()

    def library_panel(self):
        from sd_library import FIRMWARE,describe,units
        a,p=self.app,self.p
        p.card(32,150,876,72)
        self.row(186,"layers","全屏主题","#478FFF",f"本地主题 {len(a.local_themes)} 个")
        self.choose(245,186,297,a.full_theme.get(),self.themes)
        self.button(556,186,105,"刷新主题",a.reload_themes)
        self.button(672,186,99,"使用魅蓝",self.builtin)
        self.button(782,186,107,"播放纯动画",a.show_sd_loop)

        card=a.card_inventory
        busy=a.card_job is not None
        p.card(32,238,876,101)
        p.tile(64,267,"sd","#7569DB")
        p.txt(91,267,"SD 卡存储",16,INK,True)
        if busy:
            p.txt(829,268,"正在处理…",14,SUB,False,"m")
        else:
            self.button(765,268,123,"刷新 SD 卡",a.read_card_themes,False,"rotate")
        if card:
            total,used,free=card.storage
            p.txt(211,268,"总容量  "+units(total),14,SUB)
            p.txt(727,268,f"已用 {used/total:.2%}",14,BLUE,True,"r")
            p.box(52,296,836,7,3.5,"#E6ECF4")
            if used:
                width=max(3,836*used/total)
                p.box(52,296,width,7,min(3.5,width/2),BLUE)
            p.txt(52,321,"已用  "+units(used),13,INK)
            p.txt(888,321,"可用  "+units(free),13,INK,False,"r")
        else:
            p.txt(52,309,"正在核对小屏目录与本地记录…" if busy else "未取得容量信息，请检查 USB 连接和 SD 卡。",14,SUB)
        files=card.files if card else ()
        self.card_page=max(0,min(self.card_page,(len(files)-1)//5))
        pages=max(1,(len(files)+4)//5)
        self.title(367,"卡内视频")
        p.txt(124,367,f"已核实 {len(files)} 个" if card else "等待读取",13,SUB)
        if pages>1:
            p.txt(804,367,f"{self.card_page+1} / {pages}",14,INK,False,"m")
            for x,label,d in ((727,"上一页",-1),(880,"下一页",1)):
                ok=not busy and 0<=self.card_page+d<pages
                p.txt(x,367,label,14,BLUE if ok else LIGHT,False,"m")
                if ok:self.hit(x-28,351,56,32,lambda d=d:self.card_step(d))
        p.card(32,390,876,283)
        p.box(44,397,852,31,8,"#F3F5F9")
        for x,label in ((53,"视频文件"),(484,"来源 / 类型"),(647,"大小"),(780,"操作")):
            p.txt(x,413,label,13,SUB,True)
        if not files:
            p.txt(470,540,"没有找到视频" if card else ("正在读取…" if busy else "暂无可用列表"),16,SUB,False,"m")
        start=self.card_page*5
        for i,v in enumerate(files[start:start+5]):
            y=452+48*i
            if i:p.rule(52,y-24,888)
            if v.title:
                p.txt(53,y-9,v.title,14,INK,True,limit=416)
                p.txt(53,y+10,v.name,11.5,SUB,limit=416)
            else:
                p.txt(53,y,v.name,13.5,INK,limit=416)
            kind=describe(v.name)
            if not v.complete:kind="长度异常"
            p.txt(484,y,kind,13,"#A0580B" if not v.complete else "#6954B9" if "唱片" in kind else SUB)
            p.txt(647,y,units(v.size),13,SUB)
            if busy:continue
            if v.name==card.active:
                p.txt(818,y,"正在播放",14,"#138A54",True,"m")
                continue
            if v.complete:
                p.txt(780,y,"播放",14,BLUE,False,"m")
                self.hit(754,y-17,52,34,lambda v=v:a.play_card_video(v))
            if card.firmware==FIRMWARE and v.removable:
                p.txt(860,y,"删除",14,"#C63935",False,"m")
                self.hit(834,y-17,52,34,lambda v=v:a.delete_card_video(v))
            else:
                p.txt(860,y,"只读",13,LIGHT,False,"m")
        hint="部分固件可能漏列文件，已按已知文件名补查。仅可删除已核实的单个视频。"
        if card and card.firmware!=FIRMWARE:
            hint="当前固件尚未验证删除指令，仅支持查看与播放。"
        p.txt(34,705,a.card_message or hint,13,SUB if card or busy else "#BB5410",limit=870)

    def movie_poster(self,movie,y,wide=False):
        try:
            with Image.open(movie.poster) as frame:
                if frame.size!=(876,219):
                    return False
                if wide:
                    self.p.im.paste(frame.convert("RGB").resize((2*W,2*PREVIEW_H),Image.Resampling.LANCZOS),(0,2*y))
                    return True
                poster=frame.convert("RGB").resize((1752,438),Image.Resampling.LANCZOS)
            mask=Image.new("L",poster.size)
            ImageDraw.Draw(mask).rounded_rectangle((0,0,1751,437),30,fill=255)
            self.p.im.paste(poster,(64,y*2),mask)
            return True
        except (OSError,ValueError):
            return False

    def movie_panel(self):
        from sd_library import units
        a,p=self.app,self.p
        movie=a.movies.get(a.movie_choice)
        importing=a.import_job is not None
        p.txt(32,111,"我的动画",27,INK,True)
        self.button(623,111,134,"取消导入" if importing else "导入文件",
                    a.import_stop.set if importing else (None if a.copying else a.import_media),not importing,None if importing else "plus")
        self.button(769,111,139,"返回主题库",lambda:self.open_panel("library"))
        if movie:
            if not self.movie_poster(movie,148):
                p.box(32,148,876,219,16,SIDE)
                p.txt(470,258,"暂无预览",16,SUB,False,"m")
        else:
            p.box(32,148,876,219,16,"#EAF1FC")
            p.box(440,185,60,60,17,WHITE)
            p.icon("plus",470,215,30,BLUE)
            p.txt(470,275,"选择本地视频或图片" if not importing else "正在生成动画",19,INK,True,"m")
            p.txt(470,310,"MP4、MOV、MKV、GIF、AVI、WebM 及 JPG、PNG、WebP 图片",14,SUB,False,"m")
            if not importing:self.hit(32,148,876,219,a.import_media)
        p.card(32,386,876,184,3)
        self.row(417,"layers","本地动画","#478FFF",f"共 {len(a.movies)} 个，自动居中裁切至 1920 × 480")
        def change(label):
            a.movie_choice=label
            a.import_message=""
            self.invalidate()
        if movie:
            self.choose(443,417,445,movie.label,lambda:pick(self.root,"选择已导入动画",a.movies,movie.label,change,True))
        else:
            p.txt(886,417,"导入后可在这里切换",14,SUB,False,"r")
        self.row(478,"rotate","翻转 180°","#F59039","与全屏和待机共用方向，预览始终正向")
        def change_direction():
            a.save_settings()
            if a.fullscreen and a.autosend:
                a.compose()
            self.invalidate()
        self.switch(844,478,a.theme_flip,change_direction,not a.copying)
        details="视频按 32 帧/秒转换，图片生成静态循环"
        if movie:
            try:
                details=("静态图片" if movie.still else f"{movie.frames/32:.2f} 秒")+f"  ·  32 FPS  ·  {units(movie.asset(a.theme_flip.get()).stat().st_size)}"
            except OSError:
                details="找不到本地文件"
        self.row(539,"disc","循环播放","#7659D6",details)
        if movie and a.lock_scene.get()==movie.label and not a.lock_off:
            p.txt(886,539,"已用于锁屏待机",14,"#18845D",True,"r")
        p.txt(34,595,"原文件保持不变。写入 SD 卡仅保存当前方向，彻底退出后续播需在设置中开启。",13,SUB)
        if movie and not importing and not a.copying:
            self.button(32,642,276,"全屏播放",a.use_movie,True,"screen")
            self.button(332,642,276,"设为锁屏待机",lambda:a.use_movie(True),False,"disc")
            if a.card_job is None:
                self.button(632,642,276,"写入 SD 卡并播放",a.write_movie,False,"sd")
            else:
                p.txt(770,642,"SD 卡忙碌中…",14,SUB,False,"m")
        p.txt(34,697,a.import_message or "两种方向各保留一份，单个文件小于 24 MB。",14,BLUE if importing or a.copying else SUB,limit=866)

    def diagnostics(self):
        win=sheet(self.root,"运行诊断",650,492)
        px=win.px
        bar=tk.Frame(win,bg=BG)
        bar.pack(side="bottom",fill="x",padx=px(16),pady=px(12))
        body=tk.Frame(win,bg="white")
        body.pack(fill="both",expand=True,padx=px(16),pady=(px(16),0))
        scroll=tk.Scrollbar(body)
        scroll.pack(side="right",fill="y")
        text=tk.Text(body,wrap="char",font=(FAMILY,-px(14)),fg=INK,bg="white",
                     relief="flat",padx=px(14),pady=px(10),spacing3=px(4),yscrollcommand=scroll.set)
        text.pack(fill="both",expand=True)
        scroll.configure(command=text.yview)
        text.tag_configure("heading",font=(FAMILY,-px(16),"bold"))
        def refresh():
            text.configure(state="normal")
            text.delete("1.0","end")
            for line in self.app.health.describe().splitlines():
                text.insert("end",line+"\n","heading" if line.startswith(("USB 传输","进程资源","最近记录")) else ())
            text.yview_moveto(0)
            text.configure(state="disabled")
        for label,action in (("关闭",win.destroy),("刷新",refresh)):
            tk.Button(bar,text=label,command=action,width=9,font=(FAMILY,-px(14)),
                      relief="flat",bg="white",fg=INK).pack(side="right",padx=px(5))
        refresh()
        return win

    def management(self):
        if self.view=="movies":
            return self.movie_panel()
        if self.view=="shelf":
            return self.shelf()
        if self.view=="typography":
            return self.typography()
        a,p=self.app,self.p
        library=self.view=="library"
        p.txt(32,111,"主题与 SD 卡" if library else "偏好设置",27,INK,True)
        self.button(783,111,125,"返回预览",self.back)
        if library:
            label="导入中…" if a.import_job is not None else "我的动画" if a.movies else "导入动画"
            self.button(636,111,134,label,lambda:self.open_panel("movies"),True,"plus")
            self.library_panel()
        else:
            self.title(167,"小屏与传输")
            p.card(32,192,876,216,3)
            self.transmission(228)
            self.row(300,"device","重新连接小屏","#4C65D6","重新检测 USB 和 SD 卡，保留当前显示模式")
            self.button(751,300,137,"重新连接",a.retry_sd)
            if a.desktop.remote_enabled:
                self.row(372,"key","JX-13 防误点区","#F59335","在 Windows 蓝牙设置中配对遥控器后使用")
                self.button(751,372,137,"打开或关闭",a.desktop.toggle_pad)
            else:
                self.row(372,"key","JX-13 蓝牙遥控器","#858E9C","未启用。如需使用，请重新运行安装程序并勾选 JX-13")
            self.button(291,111,134,"运行诊断",self.diagnostics)
            self.button(645,111,126,"软件更新",a.update_menu)
            self.button(438,111,194,"鼠标穿屏 · "+a.edge,self.mouse_menu)
            self.title(435,"桌面与后台")
            p.card(32,455,876,204,4)
            self.row(481,"screen","电脑锁屏时","#376ED4","解锁后恢复原模式及亮度")
            self.segment(571,481,317,("播放待机动画","直接息屏"),
                         "直接息屏" if a.lock_off else "播放待机动画" if a.lock_animation.get() else None,
                         a.set_lock_policy)
            self.row(532,"layers","彻底退出时","#767C8C","点 × 仅隐藏到托盘，保留当前模式")
            self.segment(571,532,317,("SD 卡循环待机动画","直接息屏"),
                         "直接息屏" if a.exit_off else "SD 卡循环待机动画",a.set_exit_policy)
            self.row(583,"disc","待机动画","#795ADC","锁屏和退出共用，导入动画需先写卡才能退出续播")
            if a.movies:
                self.choose(547,583,341,a.lock_scene.get(),
                            lambda:pick(self.root,"选择待机动画",("海洋馆","魅蓝",*a.movies),a.lock_scene.get(),
                                        lambda v:self.setvar(a.lock_scene,v,a.toggle_standby),True))
            else:
                self.segment(637,583,251,("海洋馆","魅蓝"),a.lock_scene.get(),
                             lambda v:self.setvar(a.lock_scene,v,a.toggle_standby))
            self.row(634,"alert","托盘任务提醒","#42B775","接收 Codex 和 agy 的本机状态变化")
            self.switch(844,634,a.alerts,a.toggle_alerts)
            self.button(633,691,132,"隐藏到托盘",a.minimize_to_background)
            p.txt(847,691,"退出阅读器",15,"#D63D38",False,"m")
            self.hit(787,671,120,40,a.close)
