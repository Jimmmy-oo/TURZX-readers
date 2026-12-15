"""纯逻辑函数单元测试：编码探测、换行、章节目录、偏移校验。

覆盖 reader.py 的 encoding_for / break_line / valid_offsets / source_position，
以及 chapters.py 的 scan / requested_number。均为无副作用的纯逻辑。
"""
import io
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import chapters
import reader


def _never():
    """一个永不置位的取消事件，供 chapters.scan 使用。"""
    return threading.Event()


# ---------------------------------------------------------------------------
# encoding_for：编码探测
# ---------------------------------------------------------------------------

def test_encoding_for_detects_utf16_le_bom(tmp_path):
    path = tmp_path / "book.txt"
    path.write_bytes(b"\xff\xfe" + "你好".encode("utf-16-le"))
    assert reader.encoding_for(path) == "utf-16"


def test_encoding_for_detects_utf16_be_bom(tmp_path):
    path = tmp_path / "book.txt"
    path.write_bytes(b"\xfe\xff" + "你好".encode("utf-16-be"))
    assert reader.encoding_for(path) == "utf-16"


def test_encoding_for_utf8_with_bom(tmp_path):
    path = tmp_path / "book.txt"
    path.write_bytes(b"\xef\xbb\xbf" + "你好".encode("utf-8"))
    assert reader.encoding_for(path) == "utf-8-sig"


def test_encoding_for_plain_utf8(tmp_path):
    path = tmp_path / "book.txt"
    path.write_bytes("hello 世界".encode("utf-8"))
    assert reader.encoding_for(path) == "utf-8-sig"


def test_encoding_for_gb18030_when_not_utf8(tmp_path):
    path = tmp_path / "book.txt"
    # GB18030 编码的"你好"（不是合法 UTF-8 序列）
    path.write_bytes("你好".encode("gb18030"))
    assert reader.encoding_for(path) == "gb18030"


# ---------------------------------------------------------------------------
# valid_offsets / source_position：偏移校验
# ---------------------------------------------------------------------------

def test_valid_offsets_accepts_nonempty_int_list():
    assert reader.valid_offsets([0, 100, 200], 2048) is True


def test_valid_offsets_rejects_empty_list():
    assert reader.valid_offsets([], 2048) is False


def test_valid_offsets_rejects_over_limit():
    assert reader.valid_offsets([0] * 2049, 2048) is False


def test_valid_offsets_rejects_non_int_elements():
    assert reader.valid_offsets([0, "100"], 2048) is False
    assert reader.valid_offsets([0, None], 2048) is False


def test_valid_offsets_rejects_negative():
    assert reader.valid_offsets([-1], 2048) is False


def test_valid_offsets_rejects_non_list():
    assert reader.valid_offsets((0, 1), 2048) is False
    assert reader.valid_offsets("01", 2048) is False


def test_source_position_masks_to_low_64_bits():
    cookie = (1 << 70) | 12345
    assert reader.source_position(cookie) == 12345


# ---------------------------------------------------------------------------
# break_line：换行（含换行符与空文本边界）
# ---------------------------------------------------------------------------

def test_break_line_returns_at_newline():
    text = "第一行\n第二行"
    line, end = reader.break_line(text, 0, 32)
    assert line == "第一行"
    assert end == 4  # "第一行\n" 之后的位置


def test_break_line_at_start_newline():
    text = "\n后续"
    line, end = reader.break_line(text, 0, 32)
    assert line == ""
    assert end == 1


def test_break_line_last_char():
    # start 指向最后一个字符，应返回该字符并停在末尾
    text = "abc"
    line, end = reader.break_line(text, 2, 32)
    assert line == "c"
    assert end == 3


def test_break_line_single_char():
    text = "a"
    line, end = reader.break_line(text, 0, 32)
    assert line == "a"
    assert end == 1


def test_break_line_keeps_opening_bracket_off_line_end():
    # 行尾禁则：行末不能是开括号。17 个汉字后紧跟开括号，使断点处
    # text[end-1] 命中 NO_LINE_END，开括号应被挪到下一行。
    text = "一二三四五六七八九十一二三四五六七" + "（" + "后面内容"
    line, end = reader.break_line(text, 0, 32)
    # 断点由超宽触发，但开括号被回退，行末应是汉字而非开括号。
    assert line[-1] != "（"
    assert line[-1] == "七"
    assert text[end] == "（"  # 开括号留在了下一行首


def test_break_line_keeps_punctuation_off_line_start():
    # 行首禁则：行首不能是标点。18 个汉字后紧跟逗号，使断点处
    # text[end] 命中 NO_LINE_START，逗号应被挪到下一行。
    text = "一二三四五六七八九十一二三四五六七八" + "，" + "后面内容"
    line, end = reader.break_line(text, 0, 32)
    # 逗号不能留在行末（禁则已生效），且仍停留在原断点之后。
    assert line[-1] == "七"
    assert "，" not in line  # 逗号被排到下一行，未进入本行
    assert text[18] == "，"  # 逗号仍在原超宽断点位置


# ---------------------------------------------------------------------------
# chapters：章节目录扫描与数字解析
# ---------------------------------------------------------------------------

def test_chapters_scan_finds_numbered_headings(tmp_path):
    path = tmp_path / "book.txt"
    path.write_text("第1章 开始\n正文\n第2章 继续\n", encoding="utf-8")
    result = chapters.scan(path, "utf-8", cancelled=_never())
    assert [c.number for c in result] == [1, 2]
    assert result[0].offset == 0


def test_chapters_scan_ignores_body_text(tmp_path):
    path = tmp_path / "book.txt"
    path.write_text("这是正文\n没有章名\n", encoding="utf-8")
    result = chapters.scan(path, "utf-8", cancelled=_never())
    assert result == []


def test_chapters_scan_respects_bracket_prefix(tmp_path):
    path = tmp_path / "book.txt"
    path.write_text("【第3章】标题\n", encoding="utf-8")
    result = chapters.scan(path, "utf-8", cancelled=_never())
    assert [c.number for c in result] == [3]


def test_requested_number_parses_pure_number():
    assert chapters.requested_number("12") == 12


def test_requested_number_parses_with_chapter_word():
    assert chapters.requested_number("第12章") == 12


def test_requested_number_rejects_non_numeric():
    assert chapters.requested_number("abc") is None
    assert chapters.requested_number("") is None


def test_sparse_chapter_offsets_with_long_lines_and_newlines(tmp_path):
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        path = tmp_path/"book.txt"
        text = ("第1章 开始\r\n" + "甲乙丙\r\n"*3400
                + "无"*8192+"第45章 行中\r第2章 相邻\n第3章 末尾")
        path.write_bytes(text.encode(encoding))
        marks = chapters.scan(path, encoding, _never())
        assert [c.number for c in marks] == [1,2,3]
        with path.open(encoding=encoding) as book:
            for c in marks:
                book.seek(c.offset)
                assert book.readline().strip() == c.title
