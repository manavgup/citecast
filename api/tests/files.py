"""Documents that the tests make themselves."""

import io
import zipfile
from collections.abc import Callable, Sequence
from typing import Any

import docx
import pptx
from pypdf import PdfReader, PdfWriter

type PdfLine = tuple[str, float]  # words, and the size of the letters


def pdf(pages: Sequence[Sequence[PdfLine | str]], pictures: tuple[int, ...] = ()) -> bytes:
    """Lines from the top of each page. An empty string leaves a gap. Pages count from 1."""
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray"
        b" /BitsPerComponent 8 /Length 1 >>\nstream\n0\nendstream",
    ]
    kids: list[str] = []
    for number, lines in enumerate(pages, 1):
        content, y = b"", 760.0
        for line in lines:
            words, size = (line, 11.0) if isinstance(line, str) else line
            y -= size * 1.3
            safe = words.encode("cp1252").replace(b"\\", b"\\\\")
            safe = safe.replace(b"(", b"\\(").replace(b")", b"\\)")
            if safe:
                content += b"BT /F1 %g Tf 60 %g Td (%s) Tj ET\n" % (size, y, safe)
        picture = "/XObject << /I 4 0 R >>" if number in pictures else ""
        if picture:
            content += b"q 400 0 0 400 60 200 cm /I Do Q\n"
        objects.append(b"<< /Length %d >>\nstream\n%sendstream" % (len(content), content))
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objects)} 0 R"
            f" /Resources << /Font << /F1 3 0 R >> {picture} >> >>".encode()
        )
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    out, places = b"%PDF-1.4\n", list[int]()
    for number, one in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, one)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    size = len(objects) + 1
    return (
        out
        + b"xref\n0 %d\n0000000000 65535 f \n%s" % (size, table)
        + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, len(out))
    )


def locked(data: bytes, password: str) -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    writer.encrypt(password, f"{password}, for its owner", algorithm="AES-256")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def word(fill: Callable[[Any], None]) -> bytes:
    document = docx.Document()
    fill(document)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def slides(*fills: Callable[[Any], None]) -> bytes:
    """Each slide has a title and a body to fill."""
    deck = pptx.Presentation()
    for fill in fills:
        fill(deck.slides.add_slide(deck.slide_layouts[1]))
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def change_part(package: bytes, name: str, change: Callable[[bytes], bytes]) -> bytes:
    """The same Word or PowerPoint file, with one part inside it changed."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as old, zipfile.ZipFile(out, "w") as new:
        for item in old.infolist():
            data = old.read(item)
            new.writestr(item, change(data) if item.filename == name else data)
    return out.getvalue()
