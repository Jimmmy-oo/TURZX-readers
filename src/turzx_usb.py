"""Windows USB transport for the TURZX 8.8-inch screen (1CBE:0088).

Wire format reference: https://github.com/phstudy/turing-smart-screen-cli
Sends transient image frames, queries the interface and can restart the panel. No persistent writes.
"""
import ctypes as C
import io
from ctypes import wintypes as W
from datetime import datetime
from functools import lru_cache
from threading import Lock
from time import perf_counter_ns
from reader_health import Transfers
import struct
import uuid

from PIL import Image

PTR = C.c_void_p
DWORD = W.DWORD
BYTE = C.c_ubyte
PIPE_TIMEOUT_MS = 1800
DIRECTORY_IDLE_MS = 45

def bind(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = args
    return function

def wincheck(ok, action):
    if not ok:
        error = C.get_last_error()
        raise OSError(error, f"{action}：{C.FormatError(error).strip()}")

def cngcheck(status, action):
    if status:
        raise OSError(f"{action} (NTSTATUS 0x{status:08X})")

@lru_cache(maxsize=1)
def _usb_libraries():
    return C.WinDLL("kernel32", use_last_error=True), C.WinDLL("winusb", use_last_error=True)


def interface_paths():
    cfg = C.windll.cfgmgr32
    guid = C.create_string_buffer(uuid.UUID("dee824ef-729b-4a0e-9c14-b7117d33a817").bytes_le)
    size = bind(cfg, "CM_Get_Device_Interface_List_SizeW", DWORD, C.POINTER(DWORD), PTR, W.LPCWSTR, DWORD)
    get = bind(cfg, "CM_Get_Device_Interface_ListW", DWORD, PTR, W.LPCWSTR, W.LPWSTR, DWORD, DWORD)
    length = DWORD()
    for _ in range(3):
        if size(C.byref(length), guid, None, 0):
            break
        paths = C.create_unicode_buffer(length.value)
        if not get(guid, None, paths, length, 0):
            return [p for p in paths[:].split("\0") if r"\usb#vid_1cbe&pid_0088#" in p.lower()]
    raise OSError("无法读取 Windows 的 WinUSB 接口列表。")

@lru_cache(maxsize=1)
def crypto_api():
    cng = C.WinDLL("bcrypt")
    status = W.ULONG
    open_alg = bind(cng, "BCryptOpenAlgorithmProvider", status, C.POINTER(PTR), W.LPCWSTR, W.LPCWSTR, DWORD)
    set_prop = bind(cng, "BCryptSetProperty", status, PTR, W.LPCWSTR, PTR, DWORD, DWORD)
    make_key = bind(cng, "BCryptGenerateSymmetricKey", status, PTR, C.POINTER(PTR), PTR, DWORD, PTR, DWORD, DWORD)
    encrypt = bind(cng, "BCryptEncrypt", status, PTR, PTR, DWORD, PTR, PTR, DWORD, PTR, DWORD, C.POINTER(DWORD), DWORD)
    destroy = bind(cng, "BCryptDestroyKey", status, PTR)
    close = bind(cng, "BCryptCloseAlgorithmProvider", status, PTR, DWORD)
    return open_alg, set_prop, make_key, encrypt, destroy, close


def make_packet(command, payload, arguments=None):
    if not isinstance(command, int) or not 0 <= command <= 255:
        raise ValueError("USB 命令号须为 0–255 的整数。")
    if not isinstance(payload, (bytes, bytearray)):
        raise ValueError("USB 载荷须为字节序列。")
    clock = datetime.now()
    midnight = clock.replace(hour=0, minute=0, second=0, microsecond=0)
    header = bytearray(500)
    struct.pack_into("<4BI", header, 0, command, 0, 0x1A, 0x6D,
                     int((clock - midnight).total_seconds() * 1000))
    if arguments is None:
        struct.pack_into(">I", header, 8, len(payload))
    else:
        if len(arguments) > len(header) - 8:
            raise ValueError("USB 命令参数过长。")
        header[8:8 + len(arguments)] = arguments
    # DES-CBC is the panel's transport format. The public protocol key is also its IV.
    key_bytes = b"slv3tuzx"
    open_alg, set_prop, make_key, encrypt, destroy, close = crypto_api()
    algorithm, key = PTR(), PTR()
    cngcheck(open_alg(C.byref(algorithm), "DES", None, 0), "打开图灵屏协议加密")
    try:
        mode = C.create_unicode_buffer("ChainingModeCBC")
        cngcheck(set_prop(algorithm, "ChainingMode", mode, C.sizeof(mode), 0), "设置图灵屏协议加密模式")
        cngcheck(make_key(algorithm, C.byref(key), None, 0, C.create_string_buffer(key_bytes), 8, 0), "加载图灵屏协议密钥")
        encoded = C.create_string_buffer(504)
        size = DWORD()
        cngcheck(encrypt(key, (BYTE * 500).from_buffer(header), 500, None,
                         C.create_string_buffer(key_bytes), 8, encoded, 504, C.byref(size), 1), "编码图灵屏协议头")
        if size.value != 504:
            raise OSError("图灵屏协议头长度异常。")
        return encoded.raw + b"\0" * 6 + b"\xA1\x1A" + payload
    finally:
        if key:
            destroy(key)
        close(algorithm, 0)

class PipeInfo(C.Structure):
    _fields_ = [("kind", C.c_int), ("address", BYTE),
                ("maximum_packet_size", C.c_ushort), ("interval", BYTE)]

def set_brightness(value):
    """Volatile 0088 backlight. 0 is dark but still accepts USB commands."""
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError("亮度须为 0 到 100 的整数")
    reply = _transfer(14, arguments=bytes([value]))
    if reply[:2] != b"\x0e\xc8":
        raise OSError("小屏没有确认亮度设置。")


def display_image(png):
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) < 24:
        raise ValueError("读取到的页面不是 PNG。")
    if struct.unpack_from(">II", png, 16) != (480, 1920) or len(png) > 524288:
        raise ValueError("页面须为 480 × 1920 像素，PNG 不超过 512 KiB。")
    reply = _transfer(102, png)
    if len(reply) < 2:
        raise OSError("图灵屏对页面的应答不完整。")
    if reply[1] != 0xC8:
        raise OSError(f"图灵屏拒绝页面（状态码 {reply[1]}）。")

@lru_cache(maxsize=2)
def blank_frame(alpha):
    with io.BytesIO() as stream:
        Image.new("RGBA", (480, 1920), (0, 0, 0, alpha)).save(stream, format="PNG")
        return stream.getvalue()


def clear_display():
    display_image(blank_frame(255))
    clear_overlay()


def clear_overlay():
    display_image(blank_frame(0))


def reboot_display():
    # The device disconnects while it applies its volatile display reset.
    _transfer(11, expect_reply=False)

def panel_version():
    reply = _transfer(10)
    version = reply[8:40].split(b"\0", 1)[0].decode("ascii", errors="replace")
    if not version:
        raise OSError("小屏尚未完成重新连接。")
    return version

class DeviceUnavailable(OSError):
    """The device must be opened again before sending more commands."""


class UsbSession:
    def __init__(self):
        paths = interface_paths()
        if len(paths) != 1:
            if not paths:
                raise DeviceUnavailable("找不到图灵屏。请连接 USB，并将小屏切回 USB 副屏模式。")
            raise DeviceUnavailable("检测到多块同型号屏幕，请先保留要阅读的那块。")
        kernel, usb = _usb_libraries()
        create = bind(kernel, "CreateFileW", PTR, W.LPCWSTR, DWORD, DWORD, PTR, DWORD, DWORD, PTR)
        self.close_file = bind(kernel, "CloseHandle", W.BOOL, PTR)
        self.free = bind(usb, "WinUsb_Free", W.BOOL, PTR)
        self.write = bind(usb, "WinUsb_WritePipe", W.BOOL, PTR, BYTE, PTR, DWORD, C.POINTER(DWORD), PTR)
        self.read = bind(usb, "WinUsb_ReadPipe", W.BOOL, PTR, BYTE, PTR, DWORD, C.POINTER(DWORD), PTR)
        initialize = bind(usb, "WinUsb_Initialize", W.BOOL, PTR, C.POINTER(PTR))
        query = bind(usb, "WinUsb_QueryPipe", W.BOOL, PTR, BYTE, BYTE, C.POINTER(PipeInfo))
        self.set_policy = bind(usb, "WinUsb_SetPipePolicy", W.BOOL, PTR, BYTE, DWORD, DWORD, PTR)
        self.device = PTR()
        self.file = create(paths[0], 0xC0000000, 3, None, 3, 0x40000000, None)
        wincheck(self.file not in (None, PTR(-1).value), "打开图灵屏 USB（请先退出官方 TURZX）")
        try:
            wincheck(initialize(self.file, C.byref(self.device)), "初始化图灵屏 WinUSB")
            endpoints = {}
            for index in range(16):
                pipe = PipeInfo()
                if not query(self.device, 0, index, C.byref(pipe)):
                    break
                if pipe.kind == 2:
                    endpoints[bool(pipe.address & 0x80)] = pipe.address
            if len(endpoints) != 2:
                raise OSError("没有找到图灵屏的收发端点。")
            timeout = DWORD(PIPE_TIMEOUT_MS)
            for endpoint in endpoints.values():
                wincheck(self.set_policy(self.device, endpoint, 3, C.sizeof(timeout), C.byref(timeout)),
                         "设置图灵屏 USB 超时")
            self.input, self.output = endpoints[True], endpoints[False]
            self.response = C.create_string_buffer(512)
        except OSError:
            self.close()
            raise

    def close(self):
        if self.device:
            self.free(self.device)
            self.device = PTR()
        if self.file:
            self.close_file(self.file)
            self.file = None

    def set_read_timeout(self, milliseconds):
        timeout = DWORD(milliseconds)
        wincheck(self.set_policy(self.device, self.input, 3, C.sizeof(timeout), C.byref(timeout)),
                 "设置图灵屏 USB 读取超时")

    def read_directory_reply(self, transferred):
        data = bytearray()
        shortened = False
        try:
            # A 99 poll can leave padded fragments and zero-length packets queued.
            # Wait normally for the first packet, then read through to a short idle gap.
            for index in range(64):
                if not self.read(self.device, self.input, self.response, len(self.response),
                                 C.byref(transferred), None):
                    if index and C.get_last_error() in (121, 1460):
                        return bytes(data)
                    wincheck(False, "读取图灵屏 SD 卡目录")
                part = self.response[:transferred.value].rstrip(b"\0")
                # Directory fragments are text. Previous binary replies can share this pipe.
                if part and min(part) >= 0x20:
                    data.extend(part)
                if index == 0:
                    self.set_read_timeout(DIRECTORY_IDLE_MS)
                    shortened = True
            raise OSError("图灵屏 SD 卡目录应答超过读取上限。")
        finally:
            if shortened:
                self.set_read_timeout(PIPE_TIMEOUT_MS)

    def exchange(self, command, packet, expect_reply, raw_reply):
        transferred = DWORD()
        wincheck(self.write(self.device, self.output, C.c_char_p(packet), len(packet),
                            C.byref(transferred), None), "发送小屏命令")
        if transferred.value != len(packet):
            raise OSError(f"小屏命令未完整发送（{transferred.value}/{len(packet)} 字节）。")
        if not expect_reply:
            return None
        if command == 99 and raw_reply:
            return self.read_directory_reply(transferred)
        # Discard stale replies left by a previous controller or a failed transfer.
        for _ in range(28):
            wincheck(self.read(self.device, self.input, self.response, len(self.response),
                               C.byref(transferred), None), "等待图灵屏确认")
            length = transferred.value
            if raw_reply or length >= 2 and self.response[0][0] == command:
                return self.response[:length]
        raise OSError("图灵屏未返回匹配的确认。")


_session = None
_session_lock = Lock()


def close_session():
    global _session
    with _session_lock:
        if _session is not None:
            _session.close()
            _session = None


transfers = Transfers()


def _transfer(command, payload=b"", expect_reply=True, arguments=None, raw_reply=False):
    global _session
    packet = make_packet(command, payload, arguments)
    with _session_lock:
        started = perf_counter_ns()
        try:
            if _session is None:
                _session = UsbSession()
            reply = _session.exchange(command, packet, expect_reply, raw_reply)
            transfers.record(perf_counter_ns() - started)
            return reply
        except OSError as error:
            transfers.failure(command, error)
            if _session is not None:
                _session.close()
                _session = None
            # A lost reply can follow a successful write. Only the caller can
            # safely decide whether to retry the complete display operation.
            raise DeviceUnavailable(str(error)) from error
        finally:
            if not expect_reply and _session is not None:
                _session.close()
                _session = None
