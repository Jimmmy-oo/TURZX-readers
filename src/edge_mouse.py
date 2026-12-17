"""Opt-in main-monitor edge entry, without hooks, cursor clipping or global hotkeys."""
import ctypes as C
from ctypes import wintypes as W
import time
import tkinter as tk

OFF = "关闭"
EDGES = (OFF,"下边缘","上边缘","左边缘","右边缘")
user = C.WinDLL("user32",use_last_error=True)
user.MonitorFromPoint.argtypes = (W.POINT,W.DWORD)
user.MonitorFromPoint.restype = W.HANDLE
user.GetForegroundWindow.restype = W.HWND
user.SetForegroundWindow.argtypes = (W.HWND,)
user.GetAncestor.argtypes = (W.HWND,W.UINT)
user.GetAncestor.restype = W.HWND


def boundary(edge,x,y,w,h):
    # Never steal the corners or cross into an adjacent Windows monitor.
    if 28<=x<w-28:
        if edge=="下边缘" and y==h-1:
            return x,h
        if edge=="上边缘" and y==0:
            return x,-1
    if 28<=y<h-28:
        if edge=="左边缘" and x==0:
            return -1,y
        if edge=="右边缘" and x==w-1:
            return w,y


def area(edge,x,y,w,h):
    # Map a real strip to the 4:1 panel. Leaving its bounds always cancels.
    if edge in ("下边缘","上边缘"):
        height = min(h//2, w//4)
        top = h-height if edge=="下边缘" else 0
        return (0,top,w,height),(x,top+22 if top else height-23)
    width = min(w*3//4,h*3)
    height = width//4
    top = max(0,min(h-height,y-height//2))
    left = 0 if edge=="左边缘" else w-width
    return (left,top,width,height),(width-23 if not left else left+22,y)


def coords(rect,x,y):
    left,top,w,h = rect
    if left<=x<left+w and top<=y<top+h:
        return (x-left)*1920//w,(y-top)*480//h


def cursor():
    p = W.POINT()
    if user.GetCursorPos(C.byref(p)):
        return p.x,p.y


class EdgeMouse:
    def __init__(self,app):
        self.app = app
        self.root = app.root
        self.win = self.anchor = self.point = self.job = None
        self.cooldown = time.monotonic()+1
        self.job = self.root.after(120,self.poll)

    def ready(self):
        a = self.app
        return (a.autosend and a.connection[0]=="online" and not a.closing and not a.screen_off
                and not a.standby and not a.desktop.session_locked and not a.copying
                and not a.card_job and not a.resume_job and not a.tray_search and not self.root.grab_current())

    def poll(self):
        self.job = None
        try:
            self.tick()
        except Exception:
            self.leave()
            raise
        finally:
            if not self.app.closing and self.app.edge_mouse is self:
                self.job = self.root.after(24 if self.win else 100,self.poll)

    def tick(self):
        now = time.monotonic()
        pos = cursor()
        if not pos or not self.ready():
            self.anchor = None
            if self.win:
                self.leave(warp=False)
            return
        if self.win:
            point = coords(self.rect,*pos)
            if (not point or now-self.moved>=15 or user.GetAsyncKeyState(27)&0x8000
                    or user.GetForegroundWindow() not in (self.previous,self.foreground)):
                self.leave()
            elif point!=self.point:
                self.point,self.moved = point,now
                self.app.compose()
            return
        w,h = user.GetSystemMetrics(0),user.GetSystemMetrics(1)
        outside = boundary(self.app.edge,*pos,w,h)
        if (not outside or now<self.cooldown or user.MonitorFromPoint(W.POINT(*outside),0)
                or any(user.GetAsyncKeyState(v)&0x8000 for v in (1,2,4,16,17,18,27))):
            self.anchor = None
            return
        if self.anchor!=pos:
            self.anchor,self.since = pos,now
        elif now-self.since>=.45 and (self.app.future is None or self.app.music):
            self.enter(pos,w,h)

    def enter(self,pos,w,h):
        self.root.loadtk()
        self.anchor = None
        self.rect,target = area(self.app.edge,*pos,w,h)
        x,y,width,height = self.rect
        self.return_to = (min(w-32,max(31,pos[0])),min(h-32,max(31,pos[1])))
        self.previous = user.GetForegroundWindow()
        self.foreground = None
        win = self.win = tk.Toplevel(self.root,bg="black",cursor="none")
        win.withdraw()
        win.overrideredirect(True)
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.attributes("-topmost",True,"-alpha",0.01)
        win.bind("<ButtonRelease-1>",self.click)
        win.bind("<ButtonRelease-3>",lambda e:self.leave())
        win.bind("<Escape>",lambda e:self.leave())
        win.bind("<MouseWheel>",self.scroll)
        win.protocol("WM_DELETE_WINDOW",self.leave)
        win.deiconify()
        win.update_idletasks()
        win.focus_force()
        # Windows may keep the previous app active until the first real click.
        self.foreground = user.GetAncestor(win.winfo_id(),2)
        if not user.SetCursorPos(*target):
            self.leave(warp=False)
            return
        self.point = coords(self.rect,*target)
        self.moved = time.monotonic()
        self.app.compose()

    def click(self,event):
        from pointer_panel import hit
        a = self.app
        point = coords(self.rect,event.x_root,event.y_root)
        if not point or not self.ready():
            self.leave()
            return
        action = hit(a.screen_mode,a.side.get(),*point)
        self.moved = time.monotonic()
        if action in ("light","dim"):
            self.light(5 if action=="light" else -5)
        elif action in ("previous","next"):
            getattr(a,action)()
        elif action and action!="return":
            self.leave(restore=action=="reading" and not a.path)
            a.tray_mode(action)
        elif action:
            self.leave()

    def light(self,step):
        self.app.change_light(self.app.brightness()+step)
        if self.app._ui:
            self.app._ui.invalidate()
        self.app.compose()

    def scroll(self,event):
        if self.win and self.ready() and event.delta:
            # Wheel messages may still target the focused overlay after exit,
            # before the next pointer poll. Check the event's screen position.
            if self.app.screen_mode=="reading":
                if not self.app.path or coords(self.rect,event.x_root,event.y_root) is None:
                    return "break"
                self.moved = time.monotonic()
                self.app.wheel(event)
            else:
                self.moved = time.monotonic()
                self.light(5 if event.delta>0 else -5)
        return "break"

    def leave(self,*,restore=True,warp=True):
        if not self.win:
            return
        win,self.win = self.win,None
        self.anchor = self.point = None
        self.cooldown = time.monotonic()+1
        current = user.GetForegroundWindow()
        focused = current in (self.previous,self.foreground)
        win.destroy()
        if focused and warp:
            user.SetCursorPos(*self.return_to)
            if self.previous and current!=self.previous:
                user.SetForegroundWindow(self.previous)
        if restore and not self.app.closing and self.app.autosend:
            self.app.compose()

    def stop(self):
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        self.leave()
