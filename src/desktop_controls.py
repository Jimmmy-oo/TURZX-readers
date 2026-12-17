"""Windows tray icon and global hotkeys on a separate native window."""

from collections import deque
import threading
from tkinter import TclError
import ctypes as C
from ctypes import wintypes as W
from installation import reader_icon
from time import monotonic

from jx13_input import Jx13Input, WM_INPUT, WM_INPUT_DEVICE_CHANGE
from hotkeys import SWITCH
from jx13_filter import LocalFilter

WM_DROPFILES = 0x0233
WM_HOTKEY = 0x0312
VOLUME_ID = 0x1313
CHAPTER_ID = 0x1314
WM_TRAY = 0x8051
WM_REOPEN = 0x8052
WM_DEVICECHANGE = 0x0219
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK, WTS_SESSION_UNLOCK = 7, 8


def panel_change(address):
    # DEV_BROADCAST_DEVICEINTERFACE_W has a variable UTF-16 path at offset 28.
    if not address:
        return False
    size,kind=(W.DWORD*2).from_address(address)
    if kind!=5 or not 30<=size<=65536:
        return False
    name=C.wstring_at(address+28,(size-28)//2).lower()
    return "usb#vid_1cbe&pid_0088#" in name

WINDOW_TITLE = "图灵智显小说阅读器"
WINDOW_CLASS = "TurzxReader.Desktop.88"
INSTANCE_NAME = r"Local\TURZX.Reader.88"

user = C.WinDLL("user32", use_last_error=True)
shell = C.WinDLL("shell32", use_last_error=True)
kernel = C.WinDLL("kernel32", use_last_error=True)
LRESULT = C.c_ssize_t
Procedure = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


def bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.argtypes, fn.restype = args, result
    return fn


find_window = bind(user, "FindWindowW", W.HWND, W.LPCWSTR, W.LPCWSTR)
post = bind(user, "PostMessageW", W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
close_handle = bind(kernel, "CloseHandle", W.BOOL, W.HANDLE)
message_time = bind(user, "GetMessageTime", W.DWORD)
register_key = bind(user, "RegisterHotKey", W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
unregister_key = bind(user, "UnregisterHotKey", W.BOOL, W.HWND, C.c_int)


wts = C.WinDLL("wtsapi32",use_last_error=True)
register_session = bind(wts,"WTSRegisterSessionNotification",W.BOOL,W.HWND,W.DWORD)
unregister_session = bind(wts,"WTSUnRegisterSessionNotification",W.BOOL,W.HWND)


class SessionInfo(C.Structure):
    # WTSINFOEXW level 1 starts at an eight-byte-aligned union on Windows x64.
    _fields_=[("level",W.DWORD),("_padding",W.DWORD),("session",W.DWORD),
              ("state",C.c_int),("flags",W.LONG)]


def query_lock():
    data=C.c_void_p()
    length=W.DWORD()
    query=bind(wts,"WTSQuerySessionInformationW",W.BOOL,W.HANDLE,W.DWORD,C.c_int,
               C.POINTER(C.c_void_p),C.POINTER(W.DWORD))
    if not query(None,0xffffffff,25,C.byref(data),C.byref(length)):
        return None
    try:
        if data and length.value>=C.sizeof(SessionInfo):
            info=SessionInfo.from_address(data.value)
            if info.level==1 and info.flags in (0,1):
                return info.flags==0
    finally:
        bind(wts,"WTSFreeMemory",None,C.c_void_p)(data)


class VolumeMatch:
    """Pair only the JX-13 consumer report and hotkey from the same Windows tick."""
    def __init__(self):
        self.remote = deque(maxlen=32)
        self.pending = deque()

    def flush(self, now):
        while self.remote and now - self.remote[0][1] > 1:
            self.remote.popleft()
        forward = 0
        while self.pending and now - self.pending[0][1] >= 0.025:
            tick, _ = self.pending.popleft()
            match = next((item for item in self.remote if item[0] == tick), None)
            if match is None:
                forward += 1
            else:
                self.remote.remove(match)
        return forward


def single_instance():
    create = bind(kernel, "CreateMutexW", W.HANDLE, C.c_void_p, W.BOOL, W.LPCWSTR)
    handle = create(None, False, INSTANCE_NAME)
    error = C.get_last_error()
    if not handle:
        raise C.WinError(error)
    if error == 183:
        other = find_window(WINDOW_CLASS, None)
        if other:
            post(other, WM_REOPEN, 0, 0)
        close_handle(handle)
        return None
    return handle


class WindowClass(C.Structure):
    _fields_ = [
        ("size", W.UINT), ("style", W.UINT), ("proc", Procedure),
        ("class_extra", C.c_int), ("window_extra", C.c_int), ("instance", W.HINSTANCE),
        ("icon", W.HICON), ("cursor", W.HANDLE), ("background", W.HBRUSH),
        ("menu", W.LPCWSTR), ("name", W.LPCWSTR), ("small_icon", W.HICON),
    ]


class IconData(C.Structure):
    _fields_ = [
        ("size", W.DWORD), ("hwnd", W.HWND), ("id", W.UINT), ("flags", W.UINT),
        ("message", W.UINT), ("icon", W.HICON), ("tip", W.WCHAR * 128),
        ("state", W.DWORD), ("mask", W.DWORD), ("info", W.WCHAR * 256),
        ("version", W.UINT), ("title", W.WCHAR * 64), ("info_flags", W.DWORD),
        ("guid", C.c_byte * 16), ("balloon", W.HICON),
    ]


# Tk draws inside a native wrapper. Explorer targets that top-level HWND.
SubclassProc = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM,
                             C.c_size_t, C.c_size_t)
common = C.WinDLL("comctl32", use_last_error=True)
set_subclass = bind(common,"SetWindowSubclass",W.BOOL,W.HWND,SubclassProc,C.c_size_t,C.c_size_t)
remove_subclass = bind(common,"RemoveWindowSubclass",W.BOOL,W.HWND,SubclassProc,C.c_size_t)
next_proc = bind(common,"DefSubclassProc",LRESULT,W.HWND,W.UINT,W.WPARAM,W.LPARAM)
ancestor = bind(user,"GetAncestor",W.HWND,W.HWND,W.UINT)
accept_files = bind(shell,"DragAcceptFiles",None,W.HWND,W.BOOL)
query_file = bind(shell,"DragQueryFileW",W.UINT,W.HANDLE,W.UINT,W.LPWSTR,W.UINT)
finish_drop = bind(shell,"DragFinish",None,W.HANDLE)


def dropped_files(handle):
    paths=[]
    try:
        for index in range(query_file(handle,0xffffffff,None,0)):
            size=query_file(handle,index,None,0)
            if size:
                buf=C.create_unicode_buffer(size+1)
                if query_file(handle,index,buf,size+1)==size:
                    paths.append(buf.value)
        return paths
    finally:
        finish_drop(handle)


class DesktopControls:
    def __init__(self, root, on_open, on_exit, on_key, *, enable_remote=True):
        self.on_mode = self.on_resume = self.on_panel = self.on_session = None
        self.on_power = None
        self.screen_off = False
        self.session_locked=False
        self.session_timer=None
        self.registered_session=False
        self.root, self.on_open, self.on_exit, self.on_key = root, on_open, on_exit, on_key
        self.keys = {}
        self.on_chapter = None
        self.chapter_registered = False
        self.jx13 = None
        self.remote_enabled = enable_remote
        self.local_filter = LocalFilter() if enable_remote else None
        self.volume = VolumeMatch()
        self.volume_registered = False
        self.refresh_media = True
        self.pad = None
        self.on_drop = self.drop_hwnd = None
        self.drop_proc = SubclassProc(self.drop_message)
        self.events = deque()
        self.wake = threading.Event()
        self.timer = self.volume_job = None
        self.closed = False
        self.instance = bind(kernel, "GetModuleHandleW", W.HMODULE, W.LPCWSTR)(None)
        self.taskbar_created = bind(user, "RegisterWindowMessageW", W.UINT, W.LPCWSTR)(
            "TaskbarCreated")
        self.default_proc = bind(user, "DefWindowProcW", LRESULT, W.HWND, W.UINT,
                                 W.WPARAM, W.LPARAM)
        self.proc = Procedure(self.window_proc)
        window_class = WindowClass(size=C.sizeof(WindowClass), proc=self.proc,
                                   instance=self.instance, name=WINDOW_CLASS)
        register_class = bind(user, "RegisterClassExW", W.ATOM, C.POINTER(WindowClass))
        if not register_class(C.byref(window_class)):
            raise C.WinError(C.get_last_error())
        create_window = bind(user, "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR,
                             W.LPCWSTR, W.DWORD, C.c_int, C.c_int, C.c_int, C.c_int,
                             W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p)
        self.hwnd = create_window(0x80, WINDOW_CLASS, "", 0, 0, 0, 0, 0,
                                  None, None, self.instance, None)
        if not self.hwnd:
            raise C.WinError(C.get_last_error())
        self.listen_session()
        # Only register for WinUSB device interfaces; ignore other peripherals.
        from uuid import UUID
        import struct
        blob = C.create_string_buffer(struct.pack("<III16sI",32,5,0,
            UUID("dee824ef-729b-4a0e-9c14-b7117d33a817").bytes_le,0))
        self.notification=bind(user,"RegisterDeviceNotificationW",W.HANDLE,
                               W.HANDLE,C.c_void_p,W.DWORD)(self.hwnd,blob,0)
        load_image = bind(user, "LoadImageW", W.HANDLE, W.HINSTANCE, W.LPCWSTR, W.UINT,
                          C.c_int, C.c_int, W.UINT)
        metric = bind(user, "GetSystemMetrics", C.c_int, C.c_int)
        self.custom_icon = load_image(None, reader_icon(), 1, metric(49), metric(50), 0x0010)
        load_icon = bind(user, "LoadIconW", W.HICON, W.HINSTANCE, C.c_void_p)
        self.icon = IconData(size=C.sizeof(IconData), hwnd=self.hwnd, id=1, flags=7,
                             message=WM_TRAY, icon=self.custom_icon or load_icon(None, 32512),
                             tip=WINDOW_TITLE)
        self.notify = bind(shell, "Shell_NotifyIconW", W.BOOL, W.DWORD, C.POINTER(IconData))
        self.restore_icon()
        try:
            if enable_remote:
                self.jx13 = Jx13Input(user, bind, self.hwnd)
        except OSError:
            pass
        self.sync_media()
        # WndProc can run inside Tcl. Signal a sleeping helper, which queues
        # one call on the Tk thread instead of entering Tcl from WndProc.
        threading.Thread(target=self.wait_input, name="InputWake", daemon=True).start()

    def enable_drop(self):
        hwnd=ancestor(self.root.winfo_id(),2)  # GA_ROOT
        if self.closed or not hwnd or hwnd==self.drop_hwnd:
            return
        self.disable_drop()
        if set_subclass(hwnd,self.drop_proc,1,0):
            self.drop_hwnd=hwnd
            accept_files(hwnd,True)

    def disable_drop(self):
        if self.drop_hwnd:
            accept_files(self.drop_hwnd,False)
            remove_subclass(self.drop_hwnd,self.drop_proc,1)
            self.drop_hwnd=None

    def drop_message(self,hwnd,msg,wparam,lparam,subclass_id,ref):
        if msg==WM_DROPFILES:
            paths=dropped_files(wparam)
            if paths and not self.closed:
                self.events.append((msg,paths,0))
                self.wake.set()
            return 0
        if msg==0x0082:  # WM_NCDESTROY
            self.disable_drop()
        return next_proc(hwnd,msg,wparam,lparam)

    def listen_session(self):
        self.session_timer=None
        if self.closed:
            return
        self.registered_session=bool(register_session(self.hwnd,0))
        self.update_session(query_lock())
        if not self.registered_session:
            # TermService can start later than a tray application during logon.
            self.session_timer=self.root.after(5000,self.listen_session)

    def update_session(self,locked):
        if locked is not None and locked!=self.session_locked:
            self.session_locked=locked
            if self.on_session:
                self.on_session(locked)

    def wait_input(self):
        while self.wake.wait():
            self.wake.clear()
            if self.closed:
                return
            try:
                self.root.after(0, self.dispatch)
            except (RuntimeError, TclError):
                if self.closed:
                    return
                self.wake.set()

    def set_reading(self, enabled):
        if self.local_filter is None:
            return
        self.local_filter.set_reading(enabled)
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        if enabled:
            self.poll_filter()

    def poll_filter(self):
        self.timer = None
        if self.closed or not self.local_filter.reading:
            return
        for action in self.local_filter.poll():
            self.events.append((WM_INPUT, action, 0))
            self.wake.set()
        # The optional driver exposes a synchronous FIFO only. With no driver
        # installed, Raw Input is event driven and we only retry opening it.
        delay = 10 if self.local_filter.handle else 5000
        self.timer = self.root.after(delay, self.poll_filter)

    def flush_volume(self):
        self.volume_job = None
        if self.closed:
            return
        self.forward_volume(monotonic())
        if self.volume.pending:
            delay = max(1, 26 - int((monotonic()-self.volume.pending[0][1])*1000))
            self.volume_job = self.root.after(delay, self.flush_volume)


    def sync_media(self):
        self.refresh_media = False
        present = self.jx13 is not None and self.jx13.media_present()
        if present and not self.volume_registered:
            self.volume_registered = bool(register_key(self.hwnd, VOLUME_ID, 0, 0xAE))
        elif not present and self.volume_registered:
            unregister_key(self.hwnd, VOLUME_ID)
            self.volume_registered = False

    def forward_volume(self, now):
        # Route unrelated volume presses to the shell without reinjecting a hotkey.
        for _ in range(self.volume.flush(now)):
            self.default_proc(self.hwnd, 0x0319, self.hwnd, 9 << 16)

    def show_notice(self, text, title="图显阅读器 · AI"):
        if self.in_tray:
            notice = IconData(size=C.sizeof(IconData), hwnd=self.hwnd, id=1,
                              flags=16, title=title, info=text, info_flags=0x11)
            self.notify(1, C.byref(notice))

    def restore_icon(self):
        self.in_tray = bool(self.notify(0, C.byref(self.icon)))

    def set_chapter_key(self, enabled):
        # The tray shortcut has a separate lifetime from the mode-specific keys.
        if enabled and not self.chapter_registered:
            self.chapter_registered = bool(register_key(self.hwnd, CHAPTER_ID, 0x4002, ord("G")))
        elif not enabled and self.chapter_registered:
            unregister_key(self.hwnd, CHAPTER_ID)
            self.chapter_registered = False

    def set_keys(self, bindings, *, partial=False):
        previous = self.keys.copy()
        complete = self.update_keys(dict(bindings))
        if not complete and not partial:
            self.update_keys(previous)
        return complete

    def update_keys(self, bindings):
        unregister = bind(user, "UnregisterHotKey", W.BOOL, W.HWND, C.c_int)
        register = bind(user, "RegisterHotKey", W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
        for action, binding in tuple(self.keys.items()):
            if bindings.get(action) != binding:
                unregister(self.hwnd, action)
                del self.keys[action]
        for action, (mods, key) in bindings.items():
            if action not in self.keys and register(self.hwnd, action, mods | 0x4000, key):
                self.keys[action] = (mods, key)
        return self.keys == bindings

    def clear_keys(self):
        self.update_keys({})

    def window_proc(self, hwnd, msg, wparam, lparam):
        # Windows can dispatch this while Tcl is handling another native message.
        # Never call Tcl or render a frame from this callback.
        if self.jx13 is not None:
            if msg == WM_INPUT:
                for action in self.jx13.actions(lparam):
                    if action == SWITCH and self.volume_registered:
                        self.volume.remote.append((message_time(), monotonic()))
                    self.events.append((WM_INPUT, action, 0))
                    self.wake.set()
            elif msg == WM_INPUT_DEVICE_CHANGE:
                self.jx13.forget(lparam)
                self.refresh_media = True
                self.wake.set()
        if msg==WM_WTSSESSION_CHANGE and wparam in (WTS_SESSION_LOCK,WTS_SESSION_UNLOCK):
            self.events.append((msg,wparam,0))
            self.wake.set()
            return 0
        if msg==WM_DEVICECHANGE and wparam in (0x8000,0x8004) and panel_change(lparam):
            self.events.append((msg,wparam,0))
            self.wake.set()
            return 1
        if msg == 0x0218 and wparam in (6,7,18):  # WM_POWERBROADCAST resume
            self.events.append((msg,wparam,0))
            self.wake.set()
            return 1
        if msg == WM_HOTKEY and wparam == VOLUME_ID:
            self.volume.pending.append((message_time(), monotonic()))
            self.wake.set()
            return 0
        if msg in (WM_HOTKEY, WM_TRAY, WM_REOPEN) or msg == self.taskbar_created:
            self.events.append((msg, wparam, lparam))
            self.wake.set()
            return 0
        return self.default_proc(hwnd, msg, wparam, lparam)

    def dispatch(self):
        if self.closed:
            return
        if self.refresh_media:
            self.sync_media()
        if self.volume.pending and self.volume_job is None:
            self.flush_volume()
        while self.events and not self.closed:
            msg, action, button = self.events.popleft()
            if msg==WM_DROPFILES:
                if self.on_drop:
                    self.on_drop(action)
            elif msg==WM_WTSSESSION_CHANGE:
                self.update_session(action==WTS_SESSION_LOCK)
            elif msg == 0x0218 and self.on_resume:
                self.update_session(query_lock())
                self.on_resume()
            elif msg==WM_DEVICECHANGE and self.on_panel:
                self.on_panel(action==0x8000)
            elif msg == WM_HOTKEY and action == CHAPTER_ID:
                if self.chapter_registered and self.on_chapter:
                    self.on_chapter()
            elif msg == WM_HOTKEY:
                self.on_key(action)
            elif msg == WM_INPUT:
                self.on_key(action, remote=True)
            elif msg == WM_REOPEN or msg == WM_TRAY and button == 0x0202:
                self.on_open()
            elif msg == WM_TRAY and button == 0x0205:
                self.menu()
            elif msg == self.taskbar_created:
                self.restore_icon()

    def toggle_pad(self):
        if self.pad:
            self.pad.destroy()
            self.pad = None
            return
        import tkinter as tk
        self.root.loadtk()
        pad = self.pad = tk.Toplevel(self.root)
        pad.title("JX-13 防误点区")
        pad.attributes("-topmost", True)
        pad.geometry("260x105")
        pad.protocol("WM_DELETE_WINDOW", self.toggle_pad)
        tk.Label(pad, text="JX-13  防误点区\n将鼠标停在这里再翻页",
                 bg="#142336", fg="#bde9ef", font=("Microsoft YaHei", 11),
                 justify="center").pack(fill="both", expand=True)

    def menu(self):
        popup = bind(user, "CreatePopupMenu", W.HMENU)()
        if not popup:
            return
        append = bind(user, "AppendMenuW", W.BOOL, W.HMENU, W.UINT, C.c_size_t, W.LPCWSTR)
        destroy = bind(user, "DestroyMenu", W.BOOL, W.HMENU)
        cursor = bind(user, "GetCursorPos", W.BOOL, C.POINTER(W.POINT))
        foreground = bind(user, "SetForegroundWindow", W.BOOL, W.HWND)
        track = bind(user, "TrackPopupMenu", W.UINT, W.HMENU, W.UINT, C.c_int, C.c_int,
                     C.c_int, W.HWND, C.c_void_p)
        try:
            append(popup, 0, 1, "打开阅读器")
            if self.on_power:
                append(popup, 0, 5, "亮屏" if self.screen_off else "息屏")
            if self.on_chapter:
                hint = "\tCtrl+G" if self.chapter_registered else ""
                append(popup, 0, 4, "跳转章节" + hint)
            if self.on_mode:
                append(popup,0x800,0,None)
                for i,name in enumerate(("全屏监控","小说阅读","黑胶音乐","AI 任务"),10):
                    append(popup,0,i,name)
                append(popup,0x800,0,None)
            if self.remote_enabled:
                append(popup, 0, 3, ("关闭" if self.pad else "打开") + " JX-13 防误点区")
            append(popup, 0, 2, "退出阅读器")
            point = W.POINT()
            cursor(C.byref(point))
            foreground(self.hwnd)
            selected = track(popup, 0x102, point.x, point.y, 0, self.hwnd, None)
            post(self.hwnd, 0, 0, 0)
        finally:
            destroy(popup)
        if selected == 1:
            self.on_open()
        elif selected == 2:
            self.on_exit()
        elif selected == 5 and self.on_power:
            self.on_power()
        elif selected == 4 and self.on_chapter:
            self.on_chapter()
        elif selected == 3 and self.remote_enabled:
            self.toggle_pad()
        elif self.on_mode and 10<=selected<=13:
            self.on_mode(("fullscreen","reading","music","ai")[selected-10])

    def close(self):
        self.closed = True
        self.disable_drop()
        if self.session_timer is not None:
            self.root.after_cancel(self.session_timer)
        if self.registered_session:
            unregister_session(self.hwnd)
        self.wake.set()
        self.set_reading(False)
        if self.volume_job is not None:
            self.root.after_cancel(self.volume_job)
        self.set_chapter_key(False)
        self.clear_keys()
        if self.volume_registered:
            unregister_key(self.hwnd, VOLUME_ID)
            self.volume_registered = False
        self.forward_volume(monotonic() + 0.03)
        if self.pad:
            self.toggle_pad()
        if self.jx13 is not None:
            self.jx13.close()
            self.jx13 = None
        if self.notification:
            bind(user,"UnregisterDeviceNotification",W.BOOL,W.HANDLE)(self.notification)
            self.notification=None
        self.notify(2, C.byref(self.icon))
        bind(user, "DestroyWindow", W.BOOL, W.HWND)(self.hwnd)
        bind(user, "UnregisterClassW", W.BOOL, W.LPCWSTR, W.HINSTANCE)(
            WINDOW_CLASS, self.instance)
        if self.custom_icon:
            bind(user, "DestroyIcon", W.BOOL, W.HICON)(self.custom_icon)
