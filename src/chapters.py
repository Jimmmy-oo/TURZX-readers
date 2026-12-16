"""One heading convention per book, with text seek cookies for chapter jumps."""
from dataclasses import dataclass
import re

_DIGITS = "零一二三四五六七八九"
_TABLE = str.maketrans(_DIGITS+"〇○两兩萬", "01234567890022万")
_NUMERAL = r"[\d零〇○一二三四五六七八九两兩十百千万萬]{1,16}"
_START = r"^\s*(?:[【\[《〈]\s*)?"
_PREFIX = _START + r"第\s*"
_EPISODE = r"Episode\s*(?:[.#＃:：\-–—]\s*)?"
RULES = {"auto":"自动识别", "chapter":"第 N 章", "hua":"第 N 话", "episode":"Episode N"}
LABELS = {"chapter":"章", "hua":"话", "episode":"Episode"}
# Each candidate must start a physical line. Never promote 节、课 or 回 to chapters.
_EP_NUMBER = r"(?:\d{1,8}(?!\d)|[零〇○一二三四五六七八九两兩十百千万萬]{1,16})"
_HEADING = re.compile(_START + rf"(?:第\s*({_NUMERAL})\s*([章话話])|{_EPISODE}({_EP_NUMBER})(?![A-Za-z]|[.]\d))", re.I)
INPUT_NUMBER = re.compile(rf"^\s*(?:(?:第\s*)?({_NUMERAL})(?:\s*[章话話])?|{_EPISODE}({_NUMERAL}))\s*$",re.I)
ORDINAL = re.compile(_PREFIX + _NUMERAL)
_GROUP = re.compile(r"(?:([1-9])千)?(?:([1-9])百)?(?:([1-9])十)?([1-9])?")


def _group(text):
    """Parse one group below 万, with descending units and optional bridge zeros."""
    if text.startswith("十"):
        text = "1" + text
    if not text or text.endswith("0") or "00" in text or re.search(r"\d0|0[十百千]", text):
        return None
    match = _GROUP.fullmatch(text.replace("0", ""))
    if not match:
        return None
    return int("".join(d or "0" for d in match.groups()))


def _number(token):
    # Preserve the original eight-digit limit for digit-by-digit headings.
    text = token.translate(_TABLE)
    if text.isdecimal():
        return int(text) if len(text) <= 8 else None
    if text.startswith("0"):
        return None
    high, unit, low = text.partition("万")
    upper = _group(high)
    if not unit or upper is None:
        return upper
    if not low:
        return upper * 10000
    if low.startswith("00"):
        return None
    lower = _group(low.removeprefix("0"))
    return None if lower is None else upper * 10000 + lower


def heading(line):
    match = _HEADING.match(line)
    if not match:
        return None
    number = _number(match[1] or match[3])
    if number is None:
        return None
    kind = "episode" if match[3] else ("chapter" if match[2]=="章" else "hua")
    return kind,number


def heading_number(line,rule="chapter"):
    found=heading(line)
    return found[1] if found and rule in ("auto",found[0]) else None


def requested_number(text):
    match = INPUT_NUMBER.fullmatch(text)
    return _number(match[1] or match[2]) if match else None


def selected_rule(mode,items):
    if mode!="auto":
        return mode
    found=heading(items[0].title) if items else None
    return found[0] if found else "chapter"


def _score(items):
    # Repeated references to one number should not outweigh a numbered sequence.
    numbers=list(dict.fromkeys(item.number for item in items))
    runs=sum(b==a+1 for a,b in zip(numbers,numbers[1:]))
    return len(numbers),runs


@dataclass(frozen=True, slots=True)
class Chapter:
    number: int
    offset: int
    title: str

def scan(path, encoding, cancelled, rule="auto"):
    if rule not in RULES:
        raise ValueError("未知的章节规则")
    # Dict order breaks a tie in favour of 第 N 章. Store only headings, never the body.
    groups = {kind:[] for kind in LABELS if rule in ("auto",kind)}
    with path.open(encoding=encoding) as book:
        at_line_start = True
        # TextIOWrapper.tell() reconstructs a decoder cookie. Checkpoint every
        # 8K characters and replay only when we need an exact chapter boundary.
        checkpoint = book.tell()
        consumed = 0
        while not cancelled.is_set():
            line = book.readline(8192)
            if not line:
                break
            match = heading(line) if at_line_start else None
            if match and match[0] in groups:
                kind,number=match
                book.seek(checkpoint)
                if consumed:
                    book.read(consumed)
                offset = book.tell()
                book.read(len(line))
                groups[kind].append(Chapter(number, offset, line.strip()[:100]))
            consumed += len(line)
            if match or consumed >= 8192:
                checkpoint = book.tell()
                consumed = 0
            at_line_start = line.endswith("\n")
    if rule!="auto":
        return groups[rule]
    return max(groups.values(),key=_score)
