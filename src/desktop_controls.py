"""Windows tray icon and global hotkeys on a separate native window."""

from collections import deque
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path

from jx13_input import Jx13Input, WM_INPUT, WM_INPUT_DEVICE_CHANGE

WM_HOTKEY = 0x0312
WM_TRAY = 0x8051
WM_REOPEN = 0x8052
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


class DesktopControls:
    def __init__(self, root, on_open, on_exit, on_key):
        self.root, self.on_open, self.on_exit, self.on_key = root, on_open, on_exit, on_key
        self.keys = {}
        self.jx13 = None
        self.events = deque()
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
        load_image = bind(user, "LoadImageW", W.HANDLE, W.HINSTANCE, W.LPCWSTR, W.UINT,
                          C.c_int, C.c_int, W.UINT)
        path = Path(__file__).with_name("reader.ico")
        self.custom_icon = load_image(None, str(path), 1, 0, 0, 0x0010 | 0x0040)
        load_icon = bind(user, "LoadIconW", W.HICON, W.HINSTANCE, C.c_void_p)
        self.icon = IconData(size=C.sizeof(IconData), hwnd=self.hwnd, id=1, flags=7,
                             message=WM_TRAY, icon=self.custom_icon or load_icon(None, 32512),
                             tip=WINDOW_TITLE)
        self.notify = bind(shell, "Shell_NotifyIconW", W.BOOL, W.DWORD, C.POINTER(IconData))
        self.restore_icon()
        try:
            self.jx13 = Jx13Input(user, bind, self.hwnd)
        except OSError:
            pass
        self.timer = root.after(70, self.dispatch)

    def restore_icon(self):
        self.in_tray = bool(self.notify(0, C.byref(self.icon)))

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
        # Save only the data here and let the next Tk timer handle it.
        if self.jx13 is not None:
            if msg == WM_INPUT:
                for action in self.jx13.actions(lparam):
                    self.events.append((WM_INPUT, action, 0))
            elif msg == WM_INPUT_DEVICE_CHANGE:
                self.jx13.forget(lparam)
        if msg in (WM_HOTKEY, WM_TRAY, WM_REOPEN) or msg == self.taskbar_created:
            self.events.append((msg, wparam, lparam))
            return 0
        return self.default_proc(hwnd, msg, wparam, lparam)

    def dispatch(self):
        self.timer = None
        try:
            while self.events and not self.closed:
                msg, action, button = self.events.popleft()
                if msg == WM_HOTKEY:
                    self.on_key(action)
                elif msg == WM_INPUT:
                    self.on_key(action, remote=True)
                elif msg == WM_REOPEN or msg == WM_TRAY and button == 0x0202:
                    self.on_open()
                elif msg == WM_TRAY and button == 0x0205:
                    self.menu()
                elif msg == self.taskbar_created:
                    self.restore_icon()
        finally:
            if not self.closed:
                self.timer = self.root.after(70, self.dispatch)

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

    def close(self):
        self.closed = True
        if self.timer is not None:
            self.root.after_cancel(self.timer)
        self.clear_keys()
        if self.jx13 is not None:
            self.jx13.close()
            self.jx13 = None
        self.notify(2, C.byref(self.icon))
        bind(user, "DestroyWindow", W.BOOL, W.HWND)(self.hwnd)
        bind(user, "UnregisterClassW", W.BOOL, W.LPCWSTR, W.HINSTANCE)(
            WINDOW_CLASS, self.instance)
        if self.custom_icon:
            bind(user, "DestroyIcon", W.BOOL, W.HICON)(self.custom_icon)
