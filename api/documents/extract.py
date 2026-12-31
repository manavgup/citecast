"""Reads one file from standard input and prints its passages as JSON.

python -m api.documents.extract pdf < file

It runs as a process of its own, with little memory and time, no settings and no keys, because a
file from outside may be made to do harm (ES-04 section 9). reader.py starts it.
"""

# These libraries have few types.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportMissingTypeStubs=false, reportPrivateUsage=false

import contextlib
import io
import json
import logging
import re
import resource
import sys
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field, replace
from itertools import pairwise
from typing import Any

from api.documents.passages import (
    PARAGRAPH,
    Block,
    Page,
    clean,
    cut,
    is_contents,
    join_lines,
    repeated_lines,
    same,
)

MOST_PAGES = 1000
UNPACKED, PARTS = 500_000_000, 5000
MEMORY = 2_000_000_000
FEW_WORDS = 5
LONGEST_HEADING = 20  # words
BULLET = re.compile(r"([•▪◦‣●○■–—*-]|\(?(\d{1,2}|[a-z])[.)])\s")
NUMBERED_HEADING = re.compile(r"\d{1,2}(\.\d{1,2})*\.?\s+[A-Z][^.!?]*")
MATH = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class NotReadError(Exception):
    """The message is a code from ES-04 section 5."""


# --- PDF


@dataclass
class Line:
    text: str = ""
    size: float = 0
    bold: bool = True
    y: float | None = None


@dataclass
class PdfPage:
    number: int
    lines: list[Line] = field(default_factory=list[Line])
    missing: str | None = None


def _lines(page: Any) -> list[Line]:
    """The page's lines, with the size and weight of their letters and their height on the page."""
    lines = [Line()]

    def visit(text: str, cm: Any, tm: Any, font: Any, size: float) -> None:
        height = abs(tm[3] * cm[3]) or abs(tm[1] * cm[1]) or 1
        for number, part in enumerate(text.split("\n")):
            if number:
                lines.append(Line())
            if not part.strip():
                lines[-1].text += part
                continue
            line = lines[-1]
            line.text += part
            line.size = max(line.size, round((size or 1) * height, 1))
            line.bold &= "bold" in str((font or {}).get("/BaseFont", "")).lower()
            if line.y is None:
                line.y = tm[5] * cm[3] + cm[5]

    page.extract_text(visitor_text=visit)
    for line in lines:
        line.text = clean(line.text).replace("\n", " ")
    return [line for line in lines if line.text]


def _has_picture(resources: Any, depth: int = 3) -> bool:
    objects = resources.get_object().get("/XObject") if resources else None
    for one in (objects.get_object() if objects else {}).values():
        one = one.get_object()
        if one.get("/Subtype") == "/Image":
            return True
        inner = one.get("/Resources")
        if depth and inner and _has_picture(inner, depth - 1):
            return True
    return False


def _read_pdf_page(page: Any, number: int) -> PdfPage:
    try:
        lines = _lines(page)
        few = sum(len(line.text.split()) for line in lines) < FEW_WORDS
        picture = few and _has_picture(page.get("/Resources"))
    except MemoryError:
        raise
    except Exception:
        return PdfPage(number, [], "damaged")
    return PdfPage(number, lines, "picture_only" if picture else None)


def _is_heading(line: Line, body: float) -> bool:
    words = line.text.split()
    if len(words) > 14 or line.text[-1] in ".,;:" or not re.search(r"[^\W\d]{2}", line.text):
        return False
    numbered = NUMBERED_HEADING.fullmatch(line.text) is not None and len(words) > 1
    return line.size >= body * 1.15 or (line.size >= body * 0.98 and line.bold and not numbered)


def _headings(lines: list[Line], body: float, far: float) -> set[int]:
    """Lines in large or bold letters, unless they are part of a whole paragraph of them."""
    found: set[int] = set()
    run: list[Line] = []
    for line in [*lines, None]:
        before = run[-1] if run else None
        if before and (
            line is None
            or line.size != before.size
            or line.y is None
            or before.y is None
            or not 0 <= before.y - line.y <= max(far, line.size * 1.6)
        ):
            if sum(len(one.text.split()) for one in run) <= LONGEST_HEADING:
                found |= {id(one) for one in run if _is_heading(one, body)}
            run = []
        if line:
            run.append(line)
    return found


def _numbers(line: str) -> bool:
    words = line.split()
    return len(words) > 1 and sum(bool(re.search(r"\d", word)) for word in words) >= len(words) / 2


def _paragraphs(lines: list[Line], body: float) -> Iterator[Block]:
    gaps = [
        a.y - b.y
        for a, b in pairwise(lines)
        if a.y is not None and b.y is not None and body * 0.9 <= a.y - b.y < body * 4
    ]
    # The smallest one, because a page of short paragraphs has more wide gaps than narrow ones.
    usual = min(gaps, default=body * 1.2)
    headings = _headings(lines, body, usual * 1.4)
    group: list[Line] = []
    heading: Line | None = None

    def finish() -> Iterator[Block]:
        texts = [line.text for line in group]
        if sum(map(_numbers, texts)) >= 3:
            yield Block("\n".join(texts), "table")
        elif texts:
            yield Block(join_lines(texts))
        group.clear()

    for line in lines:
        before = group[-1] if group else heading
        gap = before.y - line.y if before and before.y is not None and line.y is not None else 0
        far = gap > usual * 1.4 or gap < -body
        if id(line) in headings:
            yield from finish()
            if heading and not far and heading.size == line.size:
                # A heading that runs over two lines.
                heading.text += f" {line.text}"
                continue
            if heading:
                yield Block(heading.text, "heading", -round(heading.size * 2))
            heading = Line(line.text, line.size, line.bold, line.y)
            continue
        if heading:
            yield Block(heading.text, "heading", -round(heading.size * 2))
            heading = None
        elif far or BULLET.match(line.text):
            yield from finish()
        group.append(line)
    yield from finish()
    if heading:
        yield Block(heading.text, "heading", -round(heading.size * 2))


def _label(block: Block) -> Block:
    """On a page with a chart, nobody can tell which number a short label belongs to. As a table,
    it gets a warning when a line rests on it."""
    short = block.kind == "text" and len(block.text.split()) < PARAGRAPH
    return replace(block, kind="table") if short else block


def read_pdf(data: bytes) -> list[Page]:
    from pypdf import PasswordType, PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED:
        raise NotReadError("password")
    if len(reader.pages) > MOST_PAGES:
        raise NotReadError("too_large")
    pages = [_read_pdf_page(page, number) for number, page in enumerate(reader.pages, 1)]
    if not any(page.lines for page in pages):
        raise NotReadError("no_text" if any(page.missing for page in pages) else "too_little")
    sizes: Counter[float] = Counter()
    for page in pages:
        for line in page.lines:
            sizes[line.size] += len(line.text)
    body = sizes.most_common(1)[0][0]
    repeated = repeated_lines([(p.number, [line.text for line in p.lines]) for p in pages])
    result: list[Page] = []
    for page in pages:
        last = len(page.lines) - 2
        edge = [
            line
            for n, line in enumerate(page.lines)
            if (n < 2 or n >= last) and same(line.text, page.number) in repeated
        ]
        rest = [line for line in page.lines if not any(line is one for one in edge)]
        if is_contents([line.text for line in rest]):
            blocks = [Block("\n".join(line.text for line in rest), left_out="contents")]
        else:
            blocks = list(_paragraphs(rest, body))
            if sum(re.search(r"[^\W\d]", line.text) is None for line in rest) >= 3:
                blocks = [_label(block) for block in blocks]
        if edge:
            blocks.append(Block("\n".join(line.text for line in edge), left_out="repeated"))
        result.append(Page(page.number, blocks, page.missing))
    return result


# --- Word and PowerPoint


def _check_package(data: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        parts = package.infolist()
    if len(parts) > PARTS or sum(part.file_size for part in parts) > UNPACKED:
        raise NotReadError("too_large")


def _table(rows: list[list[str]]) -> Block | None:
    """One line for each row, with the title of each column, so that a row makes sense alone."""
    rows = [row for row in rows if any(row)]
    if not rows:
        return None
    titles, body = rows[0], rows[1:]
    if not body:
        return Block("; ".join(cell for cell in titles if cell), "table")
    lines: list[str] = []
    for row in body:
        named = [*titles, *[""] * len(row)]
        cells = [(named[n].rstrip(":"), cell) for n, cell in enumerate(row) if cell]
        lines.append("; ".join(f"{title}: {cell}" if title else cell for title, cell in cells))
    return Block("\n".join(lines), "table")


def _word_text(element: Any) -> str:
    """Words as they stand now: with accepted and suggested additions, without what was removed."""
    parts: list[str] = []
    for child in element:
        tag = child.tag
        if tag in (f"{WORD}t", f"{MATH}t"):
            parts.append(child.text or "")
        elif tag in (f"{WORD}tab", f"{WORD}br", f"{WORD}cr"):
            parts.append(" ")
        elif tag == f"{WORD}noBreakHyphen":
            parts.append("-")
        elif tag in (f"{WORD}moveFrom", f"{WORD}drawing", f"{WORD}pict") or not isinstance(
            tag, str
        ):
            continue
        elif not tag.endswith("}AlternateContent"):
            parts.append(_word_text(child))
            if tag == f"{WORD}p":
                parts.append(" ")
    return "".join(parts)


def _word_row(row: Any) -> list[str]:
    cells: list[str] = []
    for cell in row.iter(f"{WORD}tc"):
        if next(cell.iterancestors(f"{WORD}tr")) is not row:
            continue  # it belongs to a table inside this one
        span = cell.find(f"{WORD}tcPr/{WORD}gridSpan")
        width = int(span.get(f"{WORD}val", "1")) if span is not None else 1
        cells += [clean(_word_text(cell)).replace("\n", " "), *[""] * (min(width, 100) - 1)]
    return cells


def _word_blocks(element: Any, styles: dict[str, str]) -> Iterator[Block]:
    for child in element:
        if child.tag == f"{WORD}p":
            text = clean(_word_text(child)).replace("\n", " ")
            style = child.find(f"{WORD}pPr/{WORD}pStyle")
            name = styles.get(style.get(f"{WORD}val"), "") if style is not None else ""
            if not text:
                continue
            if found := re.fullmatch(r"heading (\d)", name):
                yield Block(text, "heading", int(found[1]))
            elif name == "title":
                yield Block(text, "heading", 0)
            else:
                yield Block(text, left_out="contents" if name.startswith("toc") else None)
        elif child.tag == f"{WORD}tbl":
            rows = [
                _word_row(row)
                for row in child.iter(f"{WORD}tr")
                if next(row.iterancestors(f"{WORD}tbl")) is child
            ]
            if table := _table(rows):
                yield table
        elif child.tag in (f"{WORD}sdt", f"{WORD}sdtContent", f"{WORD}ins", f"{WORD}customXml"):
            yield from _word_blocks(child, styles)


def read_docx(data: bytes) -> list[Page]:
    import docx

    _check_package(data)
    document = docx.Document(io.BytesIO(data))
    styles = {style.style_id: (style.name or "").lower() for style in document.styles}
    return [Page(None, list(_word_blocks(document.element.body, styles)))]


def _shapes(shapes: Any) -> Iterator[Any]:
    for shape in shapes:
        if hasattr(shape, "shapes"):
            yield from _shapes(shape.shapes)
        else:
            yield shape


def _slide(slide: Any, number: int) -> Page:
    page = Page(number)
    title = slide.shapes.title
    name = clean(title.text_frame.text).replace("\n", " ") if title is not None else ""
    page.blocks.append(Block(name or f"Slide {number}", "heading"))
    picture = False
    for shape in _shapes(slide.shapes):
        if title is not None and shape.shape_id == title.shape_id:
            continue
        if shape.has_text_frame:
            texts = (clean(one.text).replace("\n", " ") for one in shape.text_frame.paragraphs)
            page.blocks += [Block(text) for text in texts if text]
        elif getattr(shape, "has_table", False):
            rows = [
                [clean(cell.text).replace("\n", " ") for cell in row.cells]
                for row in shape.table.rows
            ]
            if table := _table(rows):
                page.blocks.append(table)
        else:
            picture |= shape.shape_type is not None and "LINE" not in str(shape.shape_type)
    words = len(name.split()) + sum(len(block.text.split()) for block in page.blocks[1:])
    if len(page.blocks) == 1 and name:
        # Nothing stands under this title, so it is the slide's text.
        page.blocks.append(Block(name))
    if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
        for line in clean(slide.notes_slide.notes_text_frame.text).splitlines():
            page.blocks.append(Block(line, "notes"))
    if words < FEW_WORDS and picture:
        page.missing = "picture_only"
    return page


def read_pptx(data: bytes) -> list[Page]:
    import pptx

    _check_package(data)
    slides = pptx.Presentation(io.BytesIO(data)).slides
    if len(slides) > MOST_PAGES:
        raise NotReadError("too_large")
    pages: list[Page] = []
    for number, slide in enumerate(slides, 1):
        try:
            pages.append(_slide(slide, number))
        except MemoryError:
            raise
        except Exception:
            pages.append(Page(number, [], "damaged"))
    if pages and not any(len(page.blocks) > 1 for page in pages):
        raise NotReadError("no_text" if any(page.missing for page in pages) else "too_little")
    return pages


# --- Text


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        with contextlib.suppress(UnicodeDecodeError):
            return data.decode(encoding)
    raise NotReadError("unknown_kind")


def read_txt(data: bytes) -> list[Page]:
    parts = re.split(r"\n\s*\n", _decode(data).replace("\r\n", "\n"))
    blocks = [Block(join_lines(clean(part).splitlines())) for part in parts if clean(part)]
    return [Page(None, blocks)]


def _plain_markdown(text: str) -> str:
    text = re.sub(r"!?\[([^\]]*)\]\([^)\s]*(?:\s+\"[^\"]*\")?\)", r"\1", text)
    return re.sub(r"(\*\*|__|`|~~)(?=\S)(.+?)(?<=\S)\1", r"\2", text)


def read_md(data: bytes) -> list[Page]:
    blocks: list[Block] = []
    lines: list[str] = []
    rows: list[list[str]] = []
    code = False

    def finish() -> None:
        if lines:
            blocks.append(Block(join_lines(lines)))
            lines.clear()
        if table := _table(rows):
            blocks.append(table)
        rows.clear()

    for raw in _decode(data).splitlines():
        line = clean(raw)
        if line.startswith(("```", "~~~")):
            finish()
            code = not code
        elif not line:
            finish()
        elif code:
            lines.append(line)
        elif found := re.fullmatch(r"(#{1,6})\s+(.+?)\s*#*", line):
            finish()
            blocks.append(Block(_plain_markdown(found[2]), "heading", len(found[1])))
        elif line.startswith("|"):
            if lines:
                finish()
            cells = [clean(_plain_markdown(cell)) for cell in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                rows.append(cells)
        else:
            if rows or re.match(r"([-*+]|\d+[.)])\s", line):
                finish()
            lines.append(_plain_markdown(re.sub(r"^([-*+]|>)\s+", "", line)))
    finish()
    return [Page(None, blocks)]


READERS: dict[str, Callable[[bytes], list[Page]]] = {
    "pdf": read_pdf,
    "docx": read_docx,
    "pptx": read_pptx,
    "md": read_md,
    "txt": read_txt,
}


def _limit() -> None:
    for what, most in (
        (resource.RLIMIT_AS, MEMORY),
        (resource.RLIMIT_CPU, 300),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_CORE, 0),
    ):
        # macOS has no limit on memory. The time limit in reader.py holds everywhere.
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(what, (most, most))


def main() -> int:
    _limit()
    logging.disable()  # a library's warning could repeat words from the file
    try:
        pages = READERS[sys.argv[1]](sys.stdin.buffer.read())
        found = {
            "passages": [asdict(passage) for passage in cut(pages)],
            "missing": [{"page": p.number, "why": p.missing} for p in pages if p.missing],
            "pages": len(pages) if pages and pages[0].number else None,
        }
    except NotReadError as error:
        found = {"problem": str(error)}
    except (MemoryError, RecursionError):
        found = {"problem": "took_too_long"}
    except Exception:
        found = {"problem": "damaged"}
    print(json.dumps(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
