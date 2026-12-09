"""Build a small offset index for decimal-numbered Chinese chapter headings."""

from dataclasses import dataclass
import re

SOURCE_HEADING = re.compile(r'^\s*(?:[【\[《〈]\s*)?第\s*(\d{1,8})\s*章')
INPUT_NUMBER = re.compile(r'^\s*(?:第\s*)?(\d{1,8})(?:\s*章)?\s*$')

@dataclass(frozen=True, slots=True)
class Chapter:
    number: int
    offset: int
    title: str

def scan(path, encoding, cancelled):
    chapters = []
    with path.open(encoding=encoding) as book:
        at_line_start = True
        while not cancelled.is_set():
            offset = book.tell()
            line = book.readline(8192)
            if not line:
                break
            match = SOURCE_HEADING.match(line) if at_line_start else None
            if match:
                chapters.append(Chapter(int(match.group(1)), offset, line.strip()[:100]))
            at_line_start = line.endswith("\n")
    return chapters

def requested_number(text):
    match = INPUT_NUMBER.fullmatch(text)
    return int(match.group(1)) if match else None
