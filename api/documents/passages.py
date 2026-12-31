"""Cuts what was read into passages, and marks what is not worth using (ES-04 section 4).

Plain functions, with no files and no database.
"""

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Literal

LONGEST = 200  # words
PARAGRAPH = 5  # words. Anything shorter is a label
Kind = Literal["text", "table", "notes"]
LeftOut = Literal["contents", "repeated", "references"]
REFERENCES = re.compile(r"[\d.\s]*(references|bibliography|works cited)\s*:?", re.I)
CONTENTS_LINE = re.compile(r".*[^\W\d].*?[\s.…]+(\d{1,4})")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"“‘(]?[A-Z0-9])")
# Each of these letters is two or three in one character, which nobody types in a search.
LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
CHANGED = str.maketrans(LIGATURES | dict.fromkeys("\u00ad\u200b\u200c\u200d\u2060\ufeff", ""))


@dataclass(frozen=True)
class Block:
    """A heading, a paragraph, or the rows of a table."""

    text: str
    kind: Literal["heading", "text", "table", "notes"] = "text"
    level: int = 0  # of a heading. A smaller number stands above a larger one
    left_out: LeftOut | None = None


@dataclass
class Page:
    number: int | None  # None if the file has no pages
    blocks: list[Block] = field(default_factory=list[Block])
    missing: str | None = None  # why nothing could be read


@dataclass(frozen=True)
class Passage:
    page: int | None
    heading: str | None
    kind: Kind
    text: str
    left_out: LeftOut | None


@dataclass(frozen=True)
class Piece:
    kind: Kind
    left_out: LeftOut | None
    text: str


def clean(text: str) -> str:
    """One space between words, and nothing that PostgreSQL cannot hold."""
    text = text.translate(CHANGED).encode("utf-8", "replace").decode()
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def join_lines(lines: Iterable[str]) -> str:
    """One paragraph. A word split by a hyphen at a line end is mended."""
    text = ""
    for line in lines:
        if re.search(r"[a-z]-$", text) and re.match(r"[a-z]", line):
            text = text[:-1] + line
        else:
            text = f"{text} {line}" if text else line
    return text


def is_contents(lines: list[str]) -> bool:
    """Most lines end in a page number, and the numbers never go down, as they do in a table."""
    numbers = [int(found[1]) for line in lines if (found := CONTENTS_LINE.fullmatch(line))]
    return len(numbers) >= 4 and len(numbers) > len(lines) / 2 and numbers == sorted(numbers)


def repeated_lines(pages: list[tuple[int, list[str]]]) -> set[str]:
    """Page headers and footers. Numbers may differ, because of "Page 3 of 10"."""
    edges = Counter(
        key
        for number, lines in pages
        for key in {same(line, number) for line in [*lines[:2], *lines[-2:]]}
    )
    return {key for key, count in edges.items() if count >= max(3, len(pages) / 2)}


def same(line: str, page: int) -> str:
    """Two lines with the same result are the same header or footer. A number alone is a value
    from a chart, unless it is the number of the page."""
    if re.search(r"[^\W\d]", line):
        return re.sub(r"\d+", "#", line.casefold())
    return "#" if line == str(page) else f"{page}: {line}"


def cut(pages: Iterable[Page]) -> list[Passage]:
    result: list[Passage] = []
    above: list[tuple[int, str]] = []  # the headings that the text stands under
    references: int | None = None
    seen: set[str] = set()
    for page in pages:
        waiting: list[Piece] = []
        for block in page.blocks:
            if block.kind == "heading":
                result += _passages(page.number, above, waiting)
                waiting = []
                above = [one for one in above if one[0] < block.level]
                above.append((block.level, block.text))
                if references is not None and block.level <= references:
                    references = None
                if REFERENCES.fullmatch(block.text):
                    references = block.level
                continue
            left_out = block.left_out or ("references" if references is not None else None)
            key = block.text.casefold()
            # A few words that come back are labels in charts, such as "2026".
            whole = block.kind == "text" and len(key.split()) >= PARAGRAPH
            if left_out is None and whole and key in seen:
                left_out = "repeated"
            seen.add(key)
            waiting += [Piece(block.kind, left_out, text) for text in _short(block)]
        result += _passages(page.number, above, waiting)
    return result


def _short(block: Block) -> list[str]:
    """The block if it is short enough, or else its rows or sentences."""
    if len(block.text.split()) <= LONGEST:
        return [block.text]
    parts = block.text.split("\n") if block.kind == "table" else SENTENCE_END.split(block.text)
    return [
        " ".join(words[start : start + LONGEST])
        for words in (part.split() for part in parts)
        for start in range(0, len(words), LONGEST)
    ]


def _passages(
    page: int | None, above: list[tuple[int, str]], pieces: list[Piece]
) -> Iterator[Passage]:
    """Joins neighbours of one kind, up to the longest passage."""
    heading = " > ".join(text for _, text in above[-3:]) or None
    group: list[str] = []
    for n, piece in enumerate(pieces):
        group.append(piece.text)
        after = pieces[n + 1] if n + 1 < len(pieces) else None
        size = sum(len(text.split()) for text in group)
        if (
            after is None
            or (after.kind, after.left_out) != (piece.kind, piece.left_out)
            or size + len(after.text.split()) > LONGEST
        ):
            yield Passage(page, heading, piece.kind, "\n".join(group), piece.left_out)
            group = []


def usable_words(passages: Iterable[Passage]) -> int:
    return sum(len(one.text.split()) for one in passages if one.left_out is None)
