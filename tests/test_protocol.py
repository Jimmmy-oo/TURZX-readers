"""协议回归测试：编解包与模拟传输。

覆盖 Codex 2026-12-11 审阅指出的两条实测路径：
- 102 PNG 静态帧：确认后可能停止 SD 本地视频（SdPlaybackStopped）。
- 121 USB H.264 流：固件 0029 以零长度包确认，需 raw_reply。
同时覆盖零字节应答、超时、断线重连、停止播放顺序。

所有用例通过 monkeypatch 替换 `turzx_usb._transfer` 与 `turzx_usb.UsbSession`，
不依赖真机硬件。
"""
import ctypes as C
from collections import deque
from ctypes import wintypes as W
import io
import struct

import pytest

from PIL import Image

import sd_theme
import turzx_usb
from turzx_usb import make_packet, display_image, DeviceUnavailable


def test_sd_listing_leaves_no_directory_packets_ahead_of_file_size(monkeypatch):
    path = sd_theme.VIDEO_DIR + "first.h264"
    pending = deque()
    commands = []
    timeouts = []
    listing = (
        b"result:dir:" + sd_theme.VIDEO_DIR.encode() + b"file:first.h264/sec",
        "ond-中文.h264/".encode(),
    )
    # The device answers each poll with a padded fragment and a trailing ZLP.
    fragments = iter([b""] * 13 + list(listing) + [b""])
    session = turzx_usb.UsbSession.__new__(turzx_usb.UsbSession)
    session.device = None
    session.input, session.output = 0x81, 1
    session.response = C.create_string_buffer(512)
    session.set_read_timeout = timeouts.append
    session.close = lambda: None

    def write(_device, _endpoint, packet, length, transferred, _overlapped):
        command = packet.value[0]
        commands.append(command)
        if command == 100:
            reply = bytes([100, 0xC8]) + bytes(6) + struct.pack("<III", 1024, 1, 1023)
        elif command == 99:
            reply = next(fragments, b"")
        elif command == 98:
            reply = bytes([98, 0xC8]) + bytes(6) + struct.pack("<I", 4242)
        else:
            raise AssertionError(command)
        pending.extend((reply.ljust(512, b"\0"), b""))
        transferred._obj.value = length
        return True

    def read(_device, _endpoint, buffer, _length, transferred, _overlapped):
        if not pending:
            C.set_last_error(121)
            return False
        reply = pending.popleft()
        C.memmove(buffer, reply, len(reply))
        transferred._obj.value = len(reply)
        return True

    session.write, session.read = write, read
    monkeypatch.setattr(turzx_usb, "_session", session)
    monkeypatch.setattr(turzx_usb, "make_packet", lambda command, payload, arguments: bytes([command]))
    monkeypatch.setattr(sd_theme.time, "sleep", lambda _delay: None)

    files = sd_theme.list_videos()
    assert sd_theme.remote_size(path) == 4242
    assert files == ("first.h264", "second-中文.h264")
    assert commands == [100] + [99] * 16 + [98]
    assert timeouts[-1] == 1800

KEY_BYTES = b"slv3tuzx"  # 与 turzx_usb.make_packet 相同的 DES 密钥/IV


def _decrypt_header(packet):
    """用 Windows bcrypt 独立解码 make_packet 的 DES-CBC 加密块，返回明文头。

    加密块为 packet 的前 504 字节（500 字节明文 + PKCS7 填充到 504）。
    解密后返回前 500 字节明文，供核对 command、arguments、payload 长度等字段。
    """
    cng = C.WinDLL("bcrypt")
    PTR = C.c_void_p

    def bind(name, result, *args):
        fn = getattr(cng, name)
        fn.restype = result
        fn.argtypes = args
        return fn

    status = W.ULONG
    open_alg = bind("BCryptOpenAlgorithmProvider", status, PTR, W.LPCWSTR, W.LPCWSTR, W.DWORD)
    set_prop = bind("BCryptSetProperty", status, PTR, W.LPCWSTR, PTR, W.DWORD, W.DWORD)
    make_key = bind("BCryptGenerateSymmetricKey", status, PTR, C.POINTER(PTR), PTR, W.DWORD, PTR, W.DWORD, W.DWORD)
    decrypt = bind("BCryptDecrypt", status, PTR, PTR, W.DWORD, PTR, PTR, W.DWORD, PTR, W.DWORD, C.POINTER(W.DWORD), W.DWORD)
    destroy = bind("BCryptDestroyKey", status, PTR)
    close = bind("BCryptCloseAlgorithmProvider", status, PTR, W.DWORD)

    algorithm, key = PTR(), PTR()
    assert open_alg(C.byref(algorithm), "DES", None, 0) == 0
    try:
        mode = C.create_unicode_buffer("ChainingModeCBC")
        assert set_prop(algorithm, "ChainingMode", mode, C.sizeof(mode), 0) == 0
        assert make_key(algorithm, C.byref(key), None, 0, C.create_string_buffer(KEY_BYTES), 8, 0) == 0
        iv = C.create_string_buffer(KEY_BYTES)
        plain = C.create_string_buffer(500)
        out_len = W.DWORD()
        cipher = packet[:504]
        rc = decrypt(key, (C.c_ubyte * 504).from_buffer_copy(cipher), 504, None,
                     iv, 8, plain, 500, C.byref(out_len), 1)  # 1 = BCRYPT_BLOCK_PADDING
        assert rc == 0
        assert out_len.value == 500
        return plain.raw
    finally:
        if key:
            destroy(key)
        close(algorithm, 0)


# ---------------------------------------------------------------------------
# 1. make_packet 编解包
# ---------------------------------------------------------------------------

def test_make_packet_has_fixed_header_and_payload_tail():
    payload = b"hello"
    packet = make_packet(102, payload)
    # 头 = 504 字节加密块 + 6 字节 NUL + 2 字节 A1 1A = 512 字节，尾接 payload。
    assert len(packet) == 512 + len(payload)
    assert packet[504:510] == b"\x00" * 6
    assert packet[510:512] == b"\xA1\x1A"
    assert packet[512:] == payload


def test_make_packet_argument_branch_embeds_arguments():
    arguments = b"\x00\x01\x02\x03"
    packet = make_packet(99, b"", arguments=arguments)
    # 尾接空 payload，且魔数在位。
    assert len(packet) == 512
    assert packet[510:512] == b"\xA1\x1A"
    assert packet[512:] == b""

    # 独立解码核对：解密后的明文头第 0 字节为命令号，第 8 字节起为 arguments。
    plain = _decrypt_header(packet)
    assert plain[0] == 99
    assert plain[8:8 + len(arguments)] == arguments


def test_make_packet_payload_length_field_matches(monkeypatch):
    # 独立解码核对 arguments 为 None 分支：明文头第 8–11 字节（大端）为 payload 长度。
    payload = b"payload-bytes"
    packet = make_packet(102, payload)
    plain = _decrypt_header(packet)
    assert struct.unpack_from(">I", plain, 8)[0] == len(payload)


def test_make_packet_rejects_oversized_arguments():
    with pytest.raises(ValueError):
        make_packet(99, b"", arguments=b"x" * 600)


def test_make_packet_rejects_invalid_command():
    with pytest.raises(ValueError):
        make_packet(300, b"")  # 超出 0–255
    with pytest.raises(ValueError):
        make_packet(-1, b"")


def test_make_packet_arguments_at_exact_limit_is_accepted():
    # header 长 500，arguments 最多 492 字节（500-8）；恰好 492 应通过。
    packet = make_packet(99, b"", arguments=b"a" * 492)
    assert len(packet) == 512


def test_make_packet_rejects_non_bytes_payload():
    with pytest.raises(ValueError):
        make_packet(102, "字符串")


# ---------------------------------------------------------------------------
# 2. display_image（命令 102）PNG 校验
# ---------------------------------------------------------------------------

def _png(w=480, h=1920):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (0, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


def test_display_image_rejects_non_png(monkeypatch):
    with pytest.raises(ValueError):
        display_image(b"not-a-png")


def test_display_image_rejects_wrong_dimensions(monkeypatch):
    with pytest.raises(ValueError):
        display_image(_png(479, 1920))


def test_display_image_accepts_valid_frame_and_checks_status(monkeypatch):
    captured = {}

    def fake_transfer(command, payload=b"", expect_reply=True,
                       arguments=None, raw_reply=False):
        captured["command"] = command
        captured["payload"] = payload
        # 状态字节在 reply[1]，OK = 0xC8。
        return bytes([command, 0xC8]) + b"\x00" * 8

    monkeypatch.setattr(turzx_usb, "_transfer", fake_transfer)
    display_image(_png())
    assert captured["command"] == 102
    assert captured["payload"].startswith(b"\x89PNG")


def test_display_image_raises_on_rejected_status(monkeypatch):
    monkeypatch.setattr(turzx_usb, "_transfer",
                        lambda *a, **k: bytes([102, 0x00]) + b"\x00" * 8)
    with pytest.raises(OSError):
        display_image(_png())


def test_display_image_raises_on_short_reply(monkeypatch):
    # 设备返回过短应答（少于 2 字节）时，应报友好错误而非 IndexError。
    monkeypatch.setattr(turzx_usb, "_transfer", lambda *a, **k: b"\xC8")
    with pytest.raises(OSError):
        display_image(_png())


# ---------------------------------------------------------------------------
# 3. SD 播放停止顺序（命令 111 停止 + 112 轮询标志）
# ---------------------------------------------------------------------------

def test_stop_waits_for_playback_flag_clear(monkeypatch):
    # playback_flag() 读 reply[8]（第 9 字节）。112 第一次返回 1（仍在播放），
    # 第二次返回 0（已停）。
    calls = {"n": 0, "commands": []}

    def fake_transfer(command, payload=b"", expect_reply=True,
                      arguments=None, raw_reply=False):
        calls["commands"].append(command)
        if command == 111:
            return bytes([111, 0xC8]) + b"\x00" * 8
        if command == 112:
            calls["n"] += 1
            flag = 1 if calls["n"] == 1 else 0
            # 标志位在 reply[8]。
            return bytes([112, 0xC8]) + b"\x00" * 6 + bytes([flag])
        raise AssertionError(f"unexpected command {command}")

    # sd_theme 内部通过 `from turzx_usb import _transfer` 持有自己的引用，
    # 因此须 patch sd_theme._transfer。
    monkeypatch.setattr(sd_theme, "_transfer", fake_transfer)
    monkeypatch.setattr(sd_theme.time, "sleep", lambda _: None)
    sd_theme.stop()  # 不应抛异常

    # 完整顺序：先 111 停止，再轮询 112（第一次仍在播放、第二次已停）。
    assert calls["commands"] == [111, 112, 112]


def test_stop_raises_if_playback_never_clears(monkeypatch):
    # 命令 111 需 reply[1]==0xC8；命令 112 的 playback_flag 读 reply[8]，恒为 1。
    def fake(command, *a, **k):
        if command == 111:
            return bytes([111, 0xC8]) + b"\x00" * 8
        if command == 112:
            return bytes([112, 0xC8]) + b"\x00" * 6 + b"\x01"
        raise AssertionError(f"unexpected command {command}")

    monkeypatch.setattr(sd_theme, "_transfer", fake)
    monkeypatch.setattr(sd_theme.time, "sleep", lambda _: None)
    with pytest.raises(OSError):
        sd_theme.stop()


# ---------------------------------------------------------------------------
# 4. 121 USB H.264 流（零字节/原始应答路径）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ack_shape", [
    b"",                              # 零长度应答
    b"\x79\xC8\x00\x00\x00\x00\x00",  # 0x79 0xC8 开头的非空应答
])
def test_video_stream_pump_uses_command_121_raw_reply(monkeypatch, tmp_path, ack_shape):
    # 固件 0029 对 121 写入的应答有两种形状（零长度 / 0x79 0xC8 非空），
    # 代码用 raw_reply=True 且不校验内容，两种都应能正常泵送。
    asset = tmp_path / "clip.h264"
    asset.write_bytes(b"\x00\x00\x00\x01" + b"\x00" * 400)

    recorded = {}

    def fake_transfer(command, payload=b"", expect_reply=True,
                      arguments=None, raw_reply=False):
        recorded.setdefault("commands", []).append(command)
        if command == 121:
            recorded["raw_reply_121"] = raw_reply
            return ack_shape
        # 123 / 52 / 15 / 17 初始化。17 需至少 12 字节。
        if command == 17:
            return bytes([17]) + struct.pack(">I", 0) + b"\x00" * 8
        return bytes([command, 0xC8]) + b"\x00" * 8

    monkeypatch.setattr(sd_theme, "_transfer", fake_transfer)

    stream = sd_theme.VideoStream(asset, 24)
    try:
        delay = stream.pump()
        assert delay == 125
        assert 121 in recorded["commands"]
        assert recorded["raw_reply_121"] is True
    finally:
        stream.close()


def test_video_stream_rejects_non_h264(monkeypatch, tmp_path):
    asset = tmp_path / "bad.h264"
    asset.write_bytes(b"NOT_H264")
    monkeypatch.setattr(sd_theme, "_transfer",
                        lambda *a, **k: bytes([15, 0xC8]) + b"\x00" * 8)
    with pytest.raises(ValueError):
        sd_theme.VideoStream(asset, 24)


# ---------------------------------------------------------------------------
# 5. 断线重连：DeviceUnavailable 清理会话
# ---------------------------------------------------------------------------

def test_transfer_reconnects_after_device_unavailable(monkeypatch):
    # 第一次 exchange 抛 OSError，模拟断线；会话应被清理并转为 DeviceUnavailable。
    class FakeSession:
        def __init__(self):
            self.closed = False
        def close(self):
            self.closed = True
        def exchange(self, *a, **k):
            raise OSError("pipe broken")

    fake = FakeSession()
    monkeypatch.setattr(turzx_usb, "UsbSession", lambda: fake)
    turzx_usb._session = None

    with pytest.raises(DeviceUnavailable):
        turzx_usb._transfer(102, b"")
    assert fake.closed is True
    assert turzx_usb._session is None


# ---------------------------------------------------------------------------
# 6. SD 叠加后停止（102 成功但固件停止 SD 播放）
# ---------------------------------------------------------------------------

def test_present_detects_sd_playback_stopped(monkeypatch):
    # 模拟：display_image(102) 成功，但随后 playback_flag(112) 返回 0，
    # present 应捕获 SdPlaybackStopped 并标记 sd_overlay_rejected。
    player = sd_theme.Player()
    player.names = {}
    monkeypatch.setattr(sd_theme, "storage", lambda: (1024, 512, 512))

    class FakeAsset:
        stem = "full"
        def open(self, *a, **k):
            return io.BytesIO(b"\x00\x00\x00\x01" + b"\x00" * 32)
        def stat(self):
            class S:
                st_size = 64
            return S()

    asset = FakeAsset()

    # 让 install 返回一个已存在名，跳过真实上传。
    monkeypatch.setattr(sd_theme, "install", lambda a, expected=None: "reader-x.h264")
    monkeypatch.setattr(sd_theme, "play", lambda name: None)
    monkeypatch.setattr(sd_theme, "playback_flag", lambda: 0)
    # sd_theme 内部持有 display_image / _transfer 的独立引用，须 patch sd_theme。
    monkeypatch.setattr(sd_theme, "display_image", lambda *a, **k: None)
    monkeypatch.setattr(
        sd_theme, "_transfer",
        lambda command, *a, **k: bytes([command, 0xC8]) + b"\x00" * 8)
    monkeypatch.setattr(sd_theme.time, "sleep", lambda _: None)

    result = player.present(asset, "key", lambda: b"", fps=24)
    # 激活成功但 verify 检测到已停止 → 标记拒绝，返回 None 走回退。
    assert result is None
    assert player.sd_overlay_rejected is True


def test_present_png_then_sd_stop_then_h264_success(monkeypatch, tmp_path):
    # 完整链路：PNG 叠加成功 → 固件停止 SD 播放 → 回退 H.264 硬解成功。
    # 这是 Codex 指出的缺失用例。
    asset = tmp_path / "clip.h264"
    asset.write_bytes(b"\x00\x00\x00\x01" + b"\x00" * 400)

    player = sd_theme.Player()
    # SD 可用，install 返回已存在名（跳过上传），play 成功（SD 播放启动）。
    monkeypatch.setattr(sd_theme, "storage", lambda: (1024, 512, 512))
    monkeypatch.setattr(sd_theme, "install", lambda a, expected=None: "reader-x.h264")
    monkeypatch.setattr(sd_theme, "play", lambda name: None)
    # playback_flag 恒 0：verify 检测到 SD 停播，stop 轮询也立即返回。
    monkeypatch.setattr(sd_theme, "playback_flag", lambda: 0)

    png_calls = {"n": 0}
    h264 = {"sent": 0, "raw_reply": None}
    events = []  # 记录时序：png / flag / 121

    def fake_display(png):
        png_calls["n"] += 1
        events.append("png")

    def fake_playback_flag():
        events.append("flag")
        return 0

    def fake_transfer(command, payload=b"", expect_reply=True,
                      arguments=None, raw_reply=False):
        if command == 121:
            h264["sent"] += 1
            h264["raw_reply"] = raw_reply
            events.append("121")
            return b""  # 合法应答形状之一（零长度；非空 0x79 0xC8 亦合法）
        if command == 17:
            return bytes([17]) + struct.pack(">I", 0) + b"\x00" * 8
        if command == 122:  # 流深度
            return bytes([122, 0xC8, 0]) + b"\x00" * 6
        return bytes([command, 0xC8]) + b"\x00" * 8

    monkeypatch.setattr(sd_theme, "_transfer", fake_transfer)
    monkeypatch.setattr(sd_theme, "display_image", fake_display)
    monkeypatch.setattr(sd_theme, "playback_flag", fake_playback_flag)
    monkeypatch.setattr(sd_theme.time, "sleep", lambda _: None)

    result = player.present(asset, "key", lambda: b"png", fps=24)

    # PNG 叠加确实发生过（update_overlay 至少调用一次 display_image）。
    assert png_calls["n"] >= 1
    # SD 停播后成功回退到 H.264 硬解。
    assert player.sd_overlay_rejected is True
    # 121 视频块确实被发送，且走 raw_reply（应答内容不校验）。
    assert h264["sent"] >= 1
    assert h264["raw_reply"] is True

    # 时序断言：先发 PNG → 再检测到 SD 停播（playback_flag）→ 最后发送 121。
    first_png = events.index("png")
    first_flag = events.index("flag")
    first_121 = events.index("121")
    assert first_png < first_flag < first_121

    assert result is not None
    assert result[0] == "小屏硬解动画 · 实时数据"
    assert result[1] == 125


# ---------------------------------------------------------------------------
# 7. USB 重连成功路径：断线后重建会话并恢复
# ---------------------------------------------------------------------------

def test_transfer_recovers_after_reconnect(monkeypatch):
    # 第一次 _transfer 会话 exchange 抛 OSError → 会话清理；
    # 第二次 _transfer 应重建 UsbSession 并成功返回。
    state = {"calls": 0}

    class FlakySession:
        def __init__(self):
            state["calls"] += 1
            self.closed = False

        def close(self):
            self.closed = True

        def exchange(self, command, packet, expect_reply, raw_reply):
            if state["calls"] == 1:
                raise OSError("pipe broken")
            return bytes([command, 0xC8]) + b"\x00" * 8

    monkeypatch.setattr(turzx_usb, "UsbSession", FlakySession)
    # 用 monkeypatch 管理模块级 _session，退出后自动恢复原值，
    # 不在 usb._session 上遗留 FlakySession 残留。
    monkeypatch.setattr(turzx_usb, "_session", None)

    with pytest.raises(DeviceUnavailable):
        turzx_usb._transfer(102, b"frame")

    # 重连：新建会话，第二次成功。
    reply = turzx_usb._transfer(102, b"frame")
    assert reply[1] == 0xC8
    assert state["calls"] == 2


# ---------------------------------------------------------------------------
# 8. H.264 回退成功路径：SD 不可用时硬解成功
# ---------------------------------------------------------------------------

def test_present_falls_back_to_usb_h264_stream(monkeypatch, tmp_path):
    # SD 播放不可用（activate 失败）→ 回退到 VideoStream（命令 121），
    # 返回 "小屏硬解动画 · 实时数据" 成功结果。
    asset = tmp_path / "clip.h264"
    asset.write_bytes(b"\x00\x00\x00\x01" + b"\x00" * 400)

    player = sd_theme.Player()
    # 让 SD 激活失败：storage 返回 0 容量 → activate 抛 OSError → 记入 failures。
    monkeypatch.setattr(sd_theme, "storage", lambda: (0, 0, 0))

    def fake_transfer(command, payload=b"", expect_reply=True,
                      arguments=None, raw_reply=False):
        if command == 121:
            return b""  # 零长度确认
        if command == 17:
            return bytes([17]) + struct.pack(">I", 0) + b"\x00" * 8
        if command == 122:  # 流深度
            return bytes([122, 0xC8, 0]) + b"\x00" * 6
        return bytes([command, 0xC8]) + b"\x00" * 8

    monkeypatch.setattr(sd_theme, "_transfer", fake_transfer)
    monkeypatch.setattr(sd_theme, "display_image", lambda *a, **k: None)
    monkeypatch.setattr(sd_theme.time, "sleep", lambda _: None)

    result = player.present(asset, "key", lambda: b"", fps=24)
    assert result is not None
    assert result[0] == "小屏硬解动画 · 实时数据"
    assert result[1] == 125
