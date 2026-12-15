"""Windows desktop controls. The display and USB workers never touch this view."""
from functools import lru_cache
from pathlib import Path
import os
import re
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
    match=re.fullmatch(r"(?:第\s*)?(\d+)\s*章?",q)
    if match:
        head=re.compile(r"第\s*0*"+str(int(match[1]))+r"\s*章")
        return sorted((s for s in options if q in s.casefold() or head.search(s)),
                      key=lambda s:not head.search(s))
    return [s for s in options if q in s.casefold()]


class Painter:
    """Static vector artwork. Rebuilt on edits and resizing, never per video frame."""
    def __init__(self,w=W,h=H):
        self.im=Image.new("RGB",(w*2,h*2),BG)
        self.d=ImageDraw.Draw(self.im)

    def box(self,x,y,w,h,r,color,edge=None):
        self.d.rounded_rectangle(tuple(round(a*2) for a in (x,y,x+w,y+h)),
                                  round(2*r),fill=color,outline=edge,width=2)
    def rule(self,x,y,end):
        self.d.line((x*2,y*2,end*2,y*2),fill=HAIR,width=2)

    def txt(self,x,y,s,n=15,c=INK,b=False,anchor="l",limit=None):
        f=face(round(n*2),b)
        s=str(s).replace("\n"," ")
        if limit and f.getlength(s)>limit*2:
            s=s[:int(limit*2/n)]
            while s and f.getlength(s+"…")>limit*2:
                s=s[:-1]
            s+="…"
        self.d.text((x*2,y*2-1),s,fill=c,font=f,anchor=anchor+"m")

    def icon(self,k,x,y,size=22,c=BLUE):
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
        elif k=="caption":
            rect(2,4,22,20,3);line((6,10),(17,10));line((6,14),(13,14))
        elif k=="data":
            for a,b in ((4,15),(9,11),(14,7),(19,3)):rect(a,b,a+2,20,1,True)
        elif k=="disc":
            dot(12,12,10);dot(12,12,3);self.d.arc((*pt(5,5),*pt(19,19)),189,264,fill=c,width=width)
        elif k=="alert":
            line((2,12),(6,12),(9,4),(14,20),(17,12),(22,12))
        elif k in ("right","prev","next","down"):
            line(*{"right":((9,5),(16,12),(9,19)),"prev":((18,15),(12,9),(6,15)),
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

def sheet(root,title,w,h):
    win=tk.Toplevel(root,bg=BG)
    win.withdraw()
    win.transient(root)
    win.title(title)
    win.resizable(False,False)
    x=root.winfo_rootx()+(root.winfo_width()-w)//2
    y=root.winfo_rooty()+(root.winfo_height()-h)//2
    win.geometry(f"{w}x{h}+{max(0,x)}+{max(0,y)}")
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
    def label(s):
        tk.Label(win,text=s,font=(FAMILY,-20,"bold"),bg=BG,fg=INK).pack(anchor="w",padx=20,pady=(14,10))
    label(title)
    q=tk.StringVar()
    if search:
        bar=tk.Frame(win,bg=WHITE,highlightbackground="#CED4DD",highlightthickness=1)
        bar.pack(fill="x",padx=20,pady=(0,10))
        entry=tk.Entry(bar,textvariable=q,relief="flat",font=(FAMILY,-15),fg=INK,highlightthickness=0)
        entry.pack(fill="x",padx=9,pady=6)
    group=tk.Frame(win,bg=WHITE)
    group.pack(fill="both",expand=True,padx=20)
    values=tk.StringVar()
    lb=tk.Listbox(group,listvariable=values,font=(FAMILY,-16),fg=INK,bg=WHITE,
                  highlightthickness=0,bd=0,activestyle="none",selectbackground=BLUE,
                  selectforeground=WHITE,exportselection=False)
    sb=ttk.Scrollbar(group,orient="vertical",command=lb.yview)
    sb.pack(side="right",fill="y")
    lb.configure(yscrollcommand=sb.set)
    lb.pack(side="left",fill="both",expand=True)
    tip=tk.StringVar()
    tk.Label(win,textvariable=tip,font=(FAMILY,-13),fg=SUB,bg=BG).pack(anchor="w",padx=20,pady=10)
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
        ent=tk.Entry(win,font=("Segoe UI",-16),relief="flat",fg=INK,bg="#F1F3F7",justify="center")
        ent.insert(0,key)
        ent.place(x=240,y=y-13,width=183,height=26)
        fields.append(ent)
    cv.image=p.photo((472,344))
    cv.create_image(0,0,anchor="nw",image=cv.image)
    def save(e=None):
        error=app.commit_keys(tuple(f.get().strip() for f in fields))
        if error:
            cv.delete("error")
            cv.create_rectangle(10,223,465,286,fill=BG,outline="",tags="error")
            cv.create_text(26,254,text=error,width=414,anchor="w",fill="#C03936",font=(FAMILY,-14),tags="error")
        else:
            win.destroy()
            app.ui.invalidate()
    def press(e):
        if 290<=e.y<=328:
            if 351<=e.x<=451:save()
            elif 277<=e.x<=342:win.destroy()
            elif 17<=e.x<=101:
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
        from chapters import requested_number
        a=self.app
        query=self.query.get().strip()
        n=requested_number(query)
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
        h=min(206,max(44, min(8,len(self.matches))*24+14))
        self.panel.place(x=x,y=y,width=round(399*u.scale),height=round(h*u.scale))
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
        r.minsize(min(760,r.winfo_screenwidth()-40),min(600,r.winfo_screenheight()-100))
        ratio=min(1.45,r.winfo_screenwidth()*.86/W,(r.winfo_screenheight()-106)/H,
                  max(1.,r.winfo_fpixels("1i")/96))
        r.geometry(f"{round(W*ratio)}x{round(H*ratio)}")
        try:r.iconbitmap(str(Path(__file__).with_name("reader.ico")))
        except tk.TclError:pass
        self.cv=tk.Canvas(r,bd=0,highlightthickness=0,bg=BG,takefocus=1)
        self.cv.pack(fill="both",expand=True)
        self.view=None
        self.state="pending"
        self.message=""
        self.selection=-1
        self.targets=[]
        self.job=None
        self.board=self.picture=None
        self.scale=1
        self.ox=self.oy=0
        self.canvas_mode=None
        self.chapter=ChapterSearch(self)
        self.cv.bind("<Configure>",lambda e:self.invalidate(95))
        self.cv.bind("<Map>",lambda e:self.invalidate())
        self.cv.bind("<Unmap>",lambda e:self.release())
        self.cv.bind("<Button-1>",self.press)
        self.cv.bind("<Motion>",self.motion)
        self.cv.bind("<Leave>",lambda e:self.hover(-1))
        self.cv.bind("<MouseWheel>",self.wheel)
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
                  a.encoder_choice,a.delta,a.text_encoding,a.chapter_note):
            v.trace_add("write",self.invalidate)
        a.note.trace_add("write",self.status)
        self.invalidate()

    def release(self):
        self.chapter.hide()
        if self.job:
            self.root.after_cancel(self.job)
            self.job=None
        self.cv.delete("all")
        self.board=self.picture=None
        self.targets=[]
        self.app.thumb=self.app.image=None
        face.cache_clear()

    def invalidate(self,delay=0,*_):
        if self.app.closing:return
        if self.job:self.root.after_cancel(self.job)
        self.job=self.root.after(delay if isinstance(delay,int) else 1,self.paint)

    def project(self,x,y):
        return round(self.ox+x*self.scale),round(self.oy+y*self.scale)

    def find(self,e):
        x,y=(e.x-self.ox)/self.scale,(e.y-self.oy)/self.scale
        return next((i for i,(l,t,w,h,_) in enumerate(self.targets) if l<=x<=l+w and t<=y<=t+h),-1)

    def press(self,e):
        self.cv.focus_set()
        i=self.find(e)
        self.selection=-1
        self.hover(-1)
        if i>=0:self.targets[i][-1]()

    def wheel(self,e):
        if not self.view and not self.app.fullscreen and self.app.path and not self.chapter.opened:
            self.app.wheel(e)

    def motion(self,e):
        self.hover(self.find(e))

    def hover(self,i,keyboard=False):
        self.cv.delete("ring")
        self.cv.configure(cursor="hand2" if i>=0 and not keyboard else "")
        if i>=0:
            x,y,w,h,_=self.targets[i]
            x1,y1=self.project(x-1,y-1)
            x2,y2=self.project(x+w+1,y+h+1)
            r=round(10*self.scale)
            pts=(x1+r,y1,x2-r,y1,x2,y1,x2,y1+r,x2,y2-r,x2,y2,x2-r,y2,x1+r,y2,x1,y2,x1,y2-r,x1,y1+r,x1,y1)
            self.cv.create_polygon(pts,fill="",smooth=True,outline="#007AFF" if keyboard else "#8DC0FA",
                                   width=2 if keyboard else 1,tags="ring")

    def traverse(self,d):
        if self.targets:
            if self.selection<0 and d<0:self.selection=0
            self.cv.focus_set()
            self.selection=(self.selection+d)%len(self.targets)
            self.hover(self.selection,True)
        return "break"

    def activate(self,e):
        if 0<=self.selection<len(self.targets):
            self.targets[self.selection][-1]()
            return "break"

    def mode(self,m):
        a=self.app
        if self.root.grab_current() is not None:return
        if m=="reading" and not a.path:
            if self.root.state() in ("withdrawn","iconic"):a.show_window()
            a.open_dialog()
            return
        a.select_screen_mode(m!="reading",music=m=="music",dashboard=m=="ai")

    def changed(self,mode):
        self.view=None
        self.selection=-1
        if self.canvas_mode!=mode or self.state=="offline":
            self.app.image=self.app.thumb=None
            self.picture=None
            self.canvas_mode=mode
        self.state="pending"
        self.message=""
        self.invalidate()

    def open_panel(self,key):
        self.selection=-1
        self.view=key
        self.invalidate()

    def back(self):
        self.open_panel(None)
        self.app.compose()

    def hit(self,x,y,w,h,action):
        self.targets.append((x,y,w,h,action))

    def button(self,x,y,w,label,action,primary=False,icon=None):
        p=self.p
        p.box(x,y-18,w,36,10,BLUE if primary else WHITE,None if primary else HAIR)
        ink=WHITE if primary else INK
        if icon:p.icon(icon,x+20,y,18,ink)
        p.txt(x+w/2+(11 if icon else 0),y,label,14,ink,False,"m")
        if action:self.hit(x,y-18,w,36,action)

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



    def toolbar(self):
        p,a=self.p,self.app
        p.logo(32,18)
        p.txt(85,38,"图显阅读器",19,INK,True)
        for x,label,k,cmd in ((399,"主题库","layers",lambda:self.open_panel("library")),
                              (502,"快捷键","key",a.edit_hotkeys),
                              (604,"设置","settings",lambda:self.open_panel("settings"))):
            current=(self.view=="settings" and k=="settings") or (self.view=="library" and k=="layers")
            p.icon(k,x,38,20,BLUE if current else "#414A59")
            p.txt(x+17,38,label,14,BLUE if current else "#323D4E")
            self.hit(x-16,20,86,36,cmd)
        p.box(671,26,1,23,0,HAIR)
        self.button(687,38,98,"导出预览",a.export_page,icon="share")
        self.button(796,38,112,"打开书籍",a.open_dialog,True,"open")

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
            self.hit(x,331,217,40,lambda m=mode:self.mode(m))

    def paint(self):
        self.job=None
        a=self.app
        if a.closing or not self.cv.winfo_ismapped():return
        w,h=self.cv.winfo_width(),self.cv.winfo_height()
        self.scale=min(w/W,h/H)
        if self.scale<.3:return
        size=(round(W*self.scale),round(H*self.scale))
        self.ox,self.oy=(w-size[0])//2,(h-size[1])//2
        self.targets=[]
        self.p=p=Painter()
        self.toolbar()
        if self.view:
            self.management()
        else:
            mode=a.screen_mode
            p.box(32,79,876,219,18,"#DCE0E8")
            p.box(32,76,876,219,18,"#151D2C")
            source=a.theme_source() if mode=="fullscreen" else None
            label=("SD 卡独立播放" if source and source[0] in ("sd","loop") else
                   "打开一本 TXT 或 EPUB 开始阅读" if mode=="reading" and not a.path else
                   "等待小屏连接" if self.state=="offline" else "正在载入预览…")
            p.txt(470,186,label,16,"#CCD3E0",False,"m")
            p.txt(907,310,"1920 × 480",12.5,SUB,False,"r")
            self.modes()
            getattr(self,"page_"+mode)()
            hint=a.hotkey_pair[2]
            p.txt(34,712,"切换模式",13,SUB)
            n=min(136,max(40,len(hint)*8+18))
            p.box(99,701,n,22,6,WHITE,"#DDE2EA")
            p.txt(99+n/2,712,hint,12,SUB,True,"m",n-6)
            self.hit(96,697,n+6,30,a.switch_theme)
            if mode=="reading":
                p.txt(118+n,712,"翻页   "+a.hotkey_pair[0]+"  /  "+a.hotkey_pair[1],13,SUB,limit=245)
                p.txt(440,712,"Ctrl + G   跳转章节",13,SUB)
            else:
                p.txt(118+n,712,"Ctrl + 1 – 4   直达各模式",13,SUB)
            p.icon("rotate",826,712,16,BLUE)
            p.txt(906,712,"重新连接",14,BLUE,False,"r")
            self.hit(812,695,101,34,a.retry_sd)
        self.cv.delete("all")
        self.board=p.photo(size)
        self.p=None
        self.cv.create_image(self.ox,self.oy,image=self.board,anchor="nw")
        self.selection=-1
        self.cv.configure(cursor="")
        self.status()
        self.preview()
        self.chapter.position()

    def connected(self,state,message=""):
        if self.state==state and self.message==message:return
        self.state=state
        self.message=message
        if state=="offline":
            self.app.image=self.picture=None
            self.invalidate()
        self.status()

    def status(self,*_):
        if not self.board or self.app.closing:return
        a=self.app
        self.cv.delete("status")
        color,label={"online":("#26B45A","已连接"),"offline":("#F18223","等待连接"),
                     "pending":("#8893A5","连接中" if a.autosend else "未连接")}[self.state]
        def live(x,y,s,clr,n=13):
            self.cv.create_text(*self.project(x,y),anchor="w",text=s,fill=clr,
                                font=(FAMILY,-round(n*self.scale)),tags="status")
        self.cv.create_oval(*self.project(205,34),*self.project(213,42),fill=color,outline="",tags="status")
        live(220,38,label,SUB)
        msg=a.note.get()
        if self.view:
            if self.state=="offline" or msg.startswith(("SD 卡","小屏","正在读取小屏","已识别","未找到","读取失败","已导出","请先")):
                live(33,710,msg[:48],SUB)
            return
        if self.state=="online" and (msg.startswith(("全屏 · ","小屏硬解","H.264","黑胶唱片","AI 任务监控","电脑本地","实时数据")) or not msg):
            msg=self.message
        if a.hotkey_error:msg=a.hotkey_error
        msg=msg.replace("\n"," ")
        if len(msg)>45:msg=msg[:44]+"…"
        live(33,310,msg,SUB if self.state!="offline" else "#BB5410")

    def preview(self):
        if not self.board or self.view:return
        a=self.app
        self.cv.delete("preview")
        if a.image is None:
            self.picture=None
            return
        size=round(876*self.scale),round(219*self.scale)
        im=a.image.resize(size,Image.Resampling.LANCZOS).convert("RGBA")
        mask=Image.new("L",size,0)
        ImageDraw.Draw(mask).rounded_rectangle((0,0,size[0]-1,size[1]-1),round(16*self.scale),255)
        im.putalpha(mask)
        self.picture=ImageTk.PhotoImage(im)
        self.cv.create_image(*self.project(32,76),anchor="nw",image=self.picture,tags="preview")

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
        a,p=self.app,self.p
        src=a.theme_source()
        standalone=src and src[0] in ("sd","loop")
        p.card(32,393,876,177,3)
        self.row(423,"palette","全屏主题","#4088F7")
        self.choose(519,423,369,a.full_theme.get(),self.themes)
        if standalone:
            self.row(482,"sd","独立动画","#8D61E6","使用内置监控主题可显示实时数据和顶部信息")
            self.button(740,482,148,"返回内置监控",self.builtin)
        elif src:
            self.row(482,"spark","显示 AI 状态","#8D61E6","切换至内置魅蓝主题可使用歌词")
            self.switch(844,482,a.fullscreen_ai,lambda:a.change_header(True,True))
        else:self.header(482,True)
        self.row(541,"rotate","翻转 180°","#FF9641",
                 "卡内视频方向由文件决定" if src and src[0]=="sd" else None)
        self.switch(844,541,a.theme_flip,a.apply_theme_flip,not src or src[0]!="sd")
        p.card(32,586,876,72)
        if standalone:
            self.row(622,"layers","主题与 SD 卡","#4285ED","浏览本地主题或读取卡内视频")
            self.button(762,622,126,"管理主题",lambda:self.open_panel("library"))
        else:self.transmission(622)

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

    def page_reading(self):
        PALETTES,FONT_SIZES,SCROLL_STEPS=self.book_options
        a,p=self.app,self.p
        p.card(32,392,876,73)
        if not a.path:self.row(433,"book","未打开书籍","#FF922F","TXT / EPUB")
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
        p.card(32,479,876,206,4)
        p.txt(54,505,"字号",15,INK,True)
        def number(v,values,title,unit,cb):
            self.options(title,v,[(str(n),f"{n} {unit}") for n in values],cb)
        self.choose(104,505,110,a.size.get()+" px",lambda:number(a.size,FONT_SIZES,"正文字号","px",a.settings_changed))
        p.txt(272,505,"每次滚动",15,INK,True)
        self.choose(355,505,98,a.scroll_step.get()+" 行",lambda:number(a.scroll_step,SCROLL_STEPS,"每次滚动","行",a.save_progress))
        p.txt(557,505,"文字编码",15,INK,True)
        self.choose(651,505,237,a.text_encoding.get(),lambda:self.options("文字编码",a.text_encoding,[(n,n) for n in ENC],a.encoding_changed))
        self.row(556,"palette","阅读配色","#FE963B")
        colors=("白色","羊皮纸","护眼绿","黑色")
        self.segment(502,556,386,colors,a.palette.get(),lambda v:self.setvar(a.palette,v,a.settings_changed),
                     [PALETTES[c][0] for c in colors])
        self.row(608,"book","小说位置","#3583F2")
        self.segment(502,608,166,("左侧","右侧"),a.side.get(),lambda v:self.setvar(a.side,v,a.settings_changed))
        p.txt(738,608,"翻转 180°",14)
        self.switch(844,608,a.flip,a.settings_changed)
        self.header(659,False)

    def page_music(self):
        p,a=self.p,self.app
        p.card(32,393,876,177,3)
        self.row(423,"music","洛雪音乐","#F24468","同步专辑封面、逐字歌词和播放进度")
        p.txt(885,423,"本机 API   23330",14,SUB,False,"r")
        self.row(482,"disc","唱片编码","#745AE5")
        self.choose(599,482,289,dict(VIDEO)[a.backend],lambda:self.options("唱片编码",a.encoder_choice,VIDEO,a.change_encoder))
        self.row(541,"rotate","翻转 180°","#FF9641","与全屏和 AI 模式共用")
        self.switch(844,541,a.theme_flip,a.apply_theme_flip)
        p.card(32,586,876,72)
        self.row(622,"sd","保存唱片到 SD 卡","#3A90EF","保存后独立播放循环动画，不含实时歌词")
        self.button(737,622,150,"保存并播放",a.save_turn)

    def page_ai(self):
        p,a=self.p,self.app
        p.card(32,393,876,177,3)
        self.row(423,"spark","Codex  与  Antigravity","#8B62E4","仅在本机读取任务状态与时间")
        self.button(753,423,135,"查看最近状态",a.show_status)
        self.row(482,"alert","托盘任务提醒","#38B773")
        self.switch(844,482,a.alerts,a.toggle_alerts)
        self.row(541,"rotate","翻转 180°","#FF9641","与全屏和音乐模式共用")
        self.switch(844,541,a.theme_flip,a.apply_theme_flip)
        p.card(32,586,876,72)
        self.row(622,"caption","在其他模式显示 AI 状态","#347EF7","可以分别开启，开启后会关闭对应模式的歌词")
        for x,title,var,full in [(671,"全屏",a.fullscreen_ai,True),(786,"阅读",a.reading_ai,False)]:
            p.txt(x,622,title,14)
            self.switch(x+53,622,var,lambda f=full:a.change_header(f,True))

    def management(self):
        a,p=self.app,self.p
        library=self.view=="library"
        p.txt(32,111,"主题与 SD 卡" if library else "偏好设置",27,INK,True)
        self.button(783,111,125,"返回预览",self.back)
        if library:
            self.title(167,"全屏主题")
            p.card(32,192,876,216,3)
            self.row(228,"layers","选择主题","#478FFF",f"本地主题 {len(a.local_themes)} 个")
            self.choose(530,228,358,a.full_theme.get(),self.themes)
            self.row(300,"rotate","本地主题","#F29438","识别软件目录中的 .turtheme 文件")
            self.button(755,300,134,"刷新主题",a.reload_themes)
            self.row(372,"screen","内置监控主题","#5265DA","实时监控、歌词与 AI 状态")
            self.button(755,372,134,"使用魅蓝",self.builtin,True)
            self.title(450,"SD 卡")
            p.card(32,475,876,147,2)
            self.row(512,"sd","卡内视频","#7A66D8",
                     f"已识别 {len(a.card_themes)} 个，可在主题列表中选择" if a.card_themes else "读取后可在主题列表中选择")
            self.button(755,512,134,"读取 SD 卡",a.read_card_themes)
            self.row(585,"disc","纯动画播放","#3489F9","优先读取卡内动画，独立播放时不叠加监控")
            self.button(755,585,134,"播放纯动画",a.show_sd_loop)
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
            self.title(450,"桌面与后台")
            p.card(32,475,876,144,2)
            self.row(511,"alert","托盘任务提醒","#42B775","接收 Codex 和 agy 的本机状态变化")
            self.switch(844,511,a.alerts,a.toggle_alerts)
            self.row(583,"layers","后台运行","#767C8C","关闭窗口会保留小屏当前模式和全局快捷键")
            self.button(751,583,137,"隐藏到托盘",a.minimize_to_background)
            p.txt(854,672,"退出阅读器",15,"#D63D38",False,"m")
            self.hit(797,652,111,40,a.close)
