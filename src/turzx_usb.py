"""Windows USB transport for the TURZX 8.8-inch screen (1CBE:0088).

Wire format reference: https://github.com/phstudy/turing-smart-screen-cli
Sends transient image frames, queries the interface and can restart the panel. No persistent writes.
"""
import ctypes as C
import io
from ctypes import wintypes as W
from datetime import datetime
import struct
import uuid

from PIL import Image

PTR = C.c_void_p
DWORD = W.DWORD
BYTE = C.c_ubyte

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

def interface_paths():
    cfg = C.WinDLL("cfgmgr32")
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

def make_packet(command, payload, arguments=None):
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
    cng = C.WinDLL("bcrypt")
    status = W.ULONG
    open_alg = bind(cng, "BCryptOpenAlgorithmProvider", status, C.POINTER(PTR), W.LPCWSTR, W.LPCWSTR, DWORD)
    set_prop = bind(cng, "BCryptSetProperty", status, PTR, W.LPCWSTR, PTR, DWORD, DWORD)
    make_key = bind(cng, "BCryptGenerateSymmetricKey", status, PTR, C.POINTER(PTR), PTR, DWORD, PTR, DWORD, DWORD)
    encrypt = bind(cng, "BCryptEncrypt", status, PTR, PTR, DWORD, PTR, PTR, DWORD, PTR, DWORD, C.POINTER(DWORD), DWORD)
    destroy = bind(cng, "BCryptDestroyKey", status, PTR)
    close = bind(cng, "BCryptCloseAlgorithmProvider", status, PTR, DWORD)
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

def display_image(png):
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) < 24:
        raise ValueError("读取到的页面不是 PNG。")
    if struct.unpack_from(">II", png, 16) != (480, 1920) or len(png) > 524288:
        raise ValueError("页面须为 480 × 1920 像素，PNG 不超过 512 KiB。")
    reply = _transfer(102, png)
    if reply[1] != 0xC8:
        raise OSError(f"图灵屏拒绝页面（状态码 {reply[1]}）。")

def clear_display():
    with io.BytesIO() as stream:
        Image.new("RGBA", (480, 1920), (0, 0, 0, 255)).save(stream, format="PNG")
        display_image(stream.getvalue())
    clear_overlay()

def clear_overlay():
    with io.BytesIO() as stream:
        Image.new("RGBA", (480, 1920), (0, 0, 0, 0)).save(stream, format="PNG")
        display_image(stream.getvalue())

def reboot_display():
    # The device disconnects while it applies its volatile display reset.
    _transfer(11, expect_reply=False)

def panel_version():
    reply = _transfer(10)
    version = reply[8:40].split(b"\0", 1)[0].decode("ascii", errors="replace")
    if not version:
        raise OSError("小屏尚未完成重新连接。")
    return version

def _transfer(command, payload=b"", expect_reply=True, arguments=None, raw_reply=False):
    paths = interface_paths()
    if len(paths) != 1:
        if not paths:
            raise OSError("找不到图灵屏。请连接 USB，并在 TURZX 中切回副屏模式。")
        raise OSError("检测到多块同型号屏幕，请先保留要阅读的那块。")
    packet = make_packet(command, payload, arguments)
    kernel = C.WinDLL("kernel32", use_last_error=True)
    usb = C.WinDLL("winusb", use_last_error=True)
    create = bind(kernel, "CreateFileW", PTR, W.LPCWSTR, DWORD, DWORD, PTR, DWORD, DWORD, PTR)
    close = bind(kernel, "CloseHandle", W.BOOL, PTR)
    initialize = bind(usb, "WinUsb_Initialize", W.BOOL, PTR, C.POINTER(PTR))
    free = bind(usb, "WinUsb_Free", W.BOOL, PTR)
    query = bind(usb, "WinUsb_QueryPipe", W.BOOL, PTR, BYTE, BYTE, C.POINTER(PipeInfo))
    policy = bind(usb, "WinUsb_SetPipePolicy", W.BOOL, PTR, BYTE, DWORD, DWORD, PTR)
    write = bind(usb, "WinUsb_WritePipe", W.BOOL, PTR, BYTE, PTR, DWORD, C.POINTER(DWORD), PTR)
    read = bind(usb, "WinUsb_ReadPipe", W.BOOL, PTR, BYTE, PTR, DWORD, C.POINTER(DWORD), PTR)
    file = create(paths[0], 0xC0000000, 3, None, 3, 0x40000000, None)
    wincheck(file not in (None, PTR(-1).value), "打开图灵屏 USB（请先退出官方 TURZX）")
    device = PTR()
    try:
        wincheck(initialize(file, C.byref(device)), "初始化图灵屏 WinUSB")
        endpoints = {}
        for index in range(16):
            pipe = PipeInfo()
            if not query(device, 0, index, C.byref(pipe)):
                break
            if pipe.kind == 2:
                endpoints[bool(pipe.address & 0x80)] = pipe.address
        if len(endpoints) != 2:
            raise OSError("没有找到图灵屏的收发端点。")
        for endpoint in endpoints.values():
            timeout = DWORD(1800)
            wincheck(policy(device, endpoint, 3, C.sizeof(timeout), C.byref(timeout)), "设置图灵屏 USB 超时")
        transferred = DWORD()
        wincheck(write(device, endpoints[False], C.create_string_buffer(packet), len(packet), C.byref(transferred), None), "发送页面")
        if transferred.value != len(packet):
            raise OSError(f"页面未完整发送（{transferred.value}/{len(packet)} 字节）。")
        if not expect_reply:
            return None
        response = C.create_string_buffer(512)
        # An earlier controller can leave a reply queued on the input pipe.
        for _ in range(28):
            wincheck(read(device, endpoints[True], response, 512, C.byref(transferred), None), "等待图灵屏确认")
            if raw_reply or transferred.value >= 2 and response[0][0] == command:
                return response.raw[:transferred.value]
        raise OSError("图灵屏未返回匹配的确认。")
    finally:
        if device:
            free(device)
        close(file)
