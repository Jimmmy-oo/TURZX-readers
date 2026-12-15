"""Read the JX-13's mouse gestures and media button through Windows Raw Input."""

import ctypes as C
from ctypes import wintypes as W
import struct

from hotkeys import NEXT, PREVIOUS, SWITCH

WM_INPUT_DEVICE_CHANGE = 0x00FE
WM_INPUT = 0x00FF

_MODEL = r"hid#{00001812-0000-1000-8000-00805f9b34fb}_dev_vid&02248a_pid&8251_"
_UINT_ERROR = 0xFFFFFFFF


def is_jx13(path):
    return _MODEL in path.casefold()


class Gesture:
    def __init__(self):
        self.held = False
        self.moved = False
        self.x = self.y = 0
        self.volume_down = False

    def mouse(self, flags, dx, dy):
        if flags & 1:
            self.held = True
            self.moved = False
            self.x = self.y = 0
        if not self.held:
            return None
        self.x += dx
        self.y += dy
        self.moved = self.moved or bool(dx or dy)
        if not flags & 2:
            return None

        self.held = False
        if not self.moved:
            return NEXT  # Both physical side buttons produce the same left click.
        # The remote drags opposite to the touch direction, then recenters after release.
        axis = self.x if abs(self.x) >= abs(self.y) else self.y
        if abs(axis) >= 12:
            return PREVIOUS if axis > 0 else NEXT
        return None

    def media(self, report):
        if len(report) != 3 or report[0] != 1:
            return None
        # Bit 5 of report 1 is the measured JX-13 center button (Volume Down).
        down = bool(report[1] & 0x20)
        pressed = down and not self.volume_down
        self.volume_down = down
        return SWITCH if pressed else None


class Registration(C.Structure):
    _fields_ = [
        ("page", W.USHORT), ("usage", W.USHORT),
        ("flags", W.DWORD), ("window", W.HWND),
    ]


class Header(C.Structure):
    _fields_ = [
        ("kind", W.DWORD), ("length", W.DWORD),
        ("device", W.HANDLE), ("wparam", W.WPARAM),
    ]


class RawDevice(C.Structure):
    _fields_ = [("device", W.HANDLE), ("kind", W.DWORD)]


class Jx13Input:
    def __init__(self, user, bind, window):
        self.devices = {}
        self.list_devices = bind(user, "GetRawInputDeviceList", W.UINT,
                                 C.POINTER(RawDevice), C.POINTER(W.UINT), W.UINT)
        self.register = bind(user, "RegisterRawInputDevices", W.BOOL,
                             C.POINTER(Registration), W.UINT, W.UINT)
        self.get = bind(user, "GetRawInputData", W.UINT, W.HANDLE, W.UINT,
                        C.c_void_p, C.POINTER(W.UINT), W.UINT)
        self.info = bind(user, "GetRawInputDeviceInfoW", W.UINT, W.HANDLE, W.UINT,
                         C.c_void_p, C.POINTER(W.UINT))
        if not self.set_registration(0x2100, window):  # INPUTSINK | DEVNOTIFY
            raise C.WinError(C.get_last_error())

    def media_present(self):
        count = W.UINT()
        size = C.sizeof(RawDevice)
        if self.list_devices(None, C.byref(count), size) != 0:
            return False
        devices = (RawDevice * count.value)()
        used = self.list_devices(devices, C.byref(count), size)
        return used != _UINT_ERROR and any(
            d.kind == 2 and self.find(d.device) is not None for d in devices[:used])

    def set_registration(self, flags, window):
        sources = (Registration * 2)(
            Registration(1, 2, flags, window),   # Mouse
            Registration(12, 1, flags, window),  # Consumer control
        )
        return self.register(sources, len(sources), C.sizeof(Registration))

    def forget(self, device):
        self.devices.pop(device, None)

    def close(self):
        self.set_registration(1, None)  # RIDEV_REMOVE
        self.devices.clear()

    def find(self, device):
        if device not in self.devices:
            size = W.UINT()
            self.info(device, 0x20000007, None, C.byref(size))  # RIDI_DEVICENAME
            match = None
            if size.value:
                name = C.create_unicode_buffer(size.value)
                if self.info(device, 0x20000007, name, C.byref(size)) != _UINT_ERROR:
                    if is_jx13(name.value):
                        match = Gesture()
            self.devices[device] = match
        return self.devices[device]

    def actions(self, handle):
        header = Header()
        header_size = C.sizeof(Header)
        size = W.UINT(header_size)
        if self.get(handle, 0x10000005, C.byref(header), C.byref(size), header_size) != header_size:
            return ()
        if not header.device or header.kind not in (0, 2):
            return ()
        gesture = self.find(header.device)
        if gesture is None or not header_size <= header.length <= 16384:
            return ()

        size = W.UINT(header.length)
        data = C.create_string_buffer(size.value)
        used = self.get(handle, 0x10000003, data, C.byref(size), header_size)
        if used == _UINT_ERROR:
            return ()
        report = data.raw[header_size:used]
        if header.kind == 0 and len(report) >= 24:
            mouse_flags = struct.unpack_from("<H", report)[0]
            buttons = struct.unpack_from("<H", report, 4)[0]
            dx, dy = struct.unpack_from("<ii", report, 12)
            if mouse_flags & 1:  # Absolute coordinates are not drag deltas.
                return ()
            action = gesture.mouse(buttons, dx, dy)
            return (action,) if action is not None else ()

        if header.kind == 2 and len(report) >= 8:
            width, count = struct.unpack_from("<II", report)
            if width == 3 and 8 + count * width <= len(report):
                actions = []
                for offset in range(8, 8 + count * width, width):
                    action = gesture.media(report[offset:offset + width])
                    if action is not None:
                        actions.append(action)
                return actions
        return ()
