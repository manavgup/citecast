"""M8.2: reading files. Every file is made here, so what it holds is known."""

# These libraries have few types.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false

import io
import socket
import subprocess
import zipfile
from typing import Any

import pytest
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

from api.documents import reader
from api.documents.reader import Read, RefusedFileError, kind_of, read
from api.tests import files

FILLER = [
    "Every change starts with a written spec that states the intent and the checks.",
    "A person approves the spec before any code is written, whoever wrote it.",
]


def shown(found: Read) -> list[tuple[int | None, str | None, str, str | None, str]]:
    return [(p.page, p.heading, p.kind, p.left_out, p.text) for p in found.passages]


# --- each kind


@pytest.mark.proves("T-DOC-02", "M8.18")
def test_a_pdf_keeps_pages_headings_and_paragraphs() -> None:
    data = files.pdf(
        [
            [
                ("Change policy", 20.0),
                "",
                ("1. Approval", 15.0),
                "Every change starts with a written spec, and the pre-",
                "approved list names the exceptions.",
                "",
                "A person approves the spec before any code is written.",
            ],
            [("2. Review", 15.0), "Two people review every pull request (always)."],
        ]
    )
    assert kind_of("x", data) == "pdf"
    found = read("pdf", data)
    assert (found.state, found.pages, found.missing) == ("ready", 2, ())
    assert shown(found) == [
        (
            1,
            "Change policy > 1. Approval",
            "text",
            None,
            "Every change starts with a written spec, and the preapproved list names the"
            " exceptions.\nA person approves the spec before any code is written.",
        ),
        (
            2,
            "Change policy > 2. Review",
            "text",
            None,
            "Two people review every pull request (always).",
        ),
    ]


@pytest.mark.proves("T-DOC-02", "M8.18")
def test_rows_of_numbers_in_a_pdf_are_marked_as_a_table() -> None:
    rows = ["Canada 45.7 46.1 12%", "United States 18.8 19.0 9%", "Other 7.7 8.1 3%"]
    found = read("pdf", files.pdf([[*FILLER, "", *rows]]))
    assert [(p.kind, p.text) for p in found.passages] == [
        ("text", " ".join(FILLER)),
        ("table", "\n".join(rows)),
    ]


@pytest.mark.proves("T-DOC-02", "M8.18")
def test_word_keeps_headings_tables_and_order() -> None:
    def fill(document: Any) -> None:
        document.add_heading("Release rules", 0)
        document.add_heading("Regions", 1)
        document.add_paragraph("Each region has its own target for the first quarter.")
        table = document.add_table(rows=3, cols=3)
        rows = (("Region", "Target", "Note"), ("West", "40%", ""), ("East", "35%", "New"))
        for row, words in zip(table.rows, rows, strict=True):
            for cell, one in zip(row.cells, words, strict=True):
                cell.text = one
        document.add_heading("After release", 1)
        document.add_paragraph("Watch the change for 30 minutes after release, every time.")

    data = files.word(fill)
    assert kind_of("wrong-name.pdf", data) == "docx"
    found = read("docx", data)
    assert (found.state, found.pages) == ("ready", None)
    assert shown(found) == [
        (
            None,
            "Release rules > Regions",
            "text",
            None,
            "Each region has its own target for the first quarter.",
        ),
        (
            None,
            "Release rules > Regions",
            "table",
            None,
            "Region: West; Target: 40%\nRegion: East; Target: 35%; Note: New",
        ),
        (
            None,
            "Release rules > After release",
            "text",
            None,
            "Watch the change for 30 minutes after release, every time.",
        ),
    ]


def test_word_text_that_the_library_skips_is_still_read() -> None:
    """Text in a form field and suggested additions count. Removed text does not."""

    def fill(document: Any) -> None:
        paragraph = document.add_paragraph("Changes need ")
        for tag, text_tag, words in (("w:ins", "w:t", "approval"), ("w:del", "w:delText", "gone")):
            change = OxmlElement(tag)
            run, letters = OxmlElement("w:r"), OxmlElement(text_tag)
            letters.text = words
            run.append(letters)
            change.append(run)
            paragraph._p.append(change)
        for words in FILLER:
            document.add_paragraph(words)
        field = parse_xml(
            f"<w:sdt {nsdecls('w')}><w:sdtContent><w:p><w:r><w:t>Text in a form field stays."
            "</w:t></w:r></w:p></w:sdtContent></w:sdt>"
        )
        document.element.body.insert(1, field)
        assert document.element.body[1].tag == qn("w:sdt")

    text = "\n".join(p.text for p in read("docx", files.word(fill)).passages)
    assert text == "\n".join(["Changes need approval", "Text in a form field stays.", *FILLER])


@pytest.mark.proves("T-DOC-02", "M8.18")
def test_slides_keep_numbers_tables_and_speaker_notes() -> None:
    def first(slide: Any) -> None:
        slide.shapes.title.text = "Who approves"
        slide.placeholders[1].text = "A person approves the spec.\nAn agent may only draft it."
        slide.notes_slide.notes_text_frame.text = "Say that the approval must be written down."

    def second(slide: Any) -> None:
        slide.shapes.title.text = "Targets"
        table = slide.shapes.add_table(2, 2, 0, 0, 5_000_000, 1_000_000).table
        for row, words in zip(table.rows, (("Region", "Target"), ("West", "40%")), strict=True):
            for cell, one in zip(row.cells, words, strict=True):
                cell.text = one

    data = files.slides(first, second)
    assert kind_of("deck", data) == "pptx"
    found = read("pptx", data)
    assert (found.state, found.pages) == ("ready", 2)
    assert shown(found) == [
        (
            1,
            "Who approves",
            "text",
            None,
            "A person approves the spec.\nAn agent may only draft it.",
        ),
        (1, "Who approves", "notes", None, "Say that the approval must be written down."),
        (2, "Targets", "table", None, "Region: West; Target: 40%"),
    ]


@pytest.mark.proves("T-DOC-02", "M8.18")
def test_markdown_and_text() -> None:
    markdown = (
        "# Policy\n\nEvery **change** starts\nwith a [spec](https://example.com/a).\n\n"
        "## Limits\n\n- Two people review `main`.\n- Wait 30 minutes.\n\n"
        "| Region | Target |\n|---|:-:|\n| West | 40% |\n\n" + " ".join(FILLER)
    )
    assert kind_of("Policy.MD", markdown.encode()) == "md"
    found = read("md", markdown.encode())
    assert shown(found) == [
        (None, "Policy", "text", None, "Every change starts with a spec."),
        (
            None,
            "Policy > Limits",
            "text",
            None,
            "Two people review main.\nWait 30 minutes.",
        ),
        (None, "Policy > Limits", "table", None, "Region: West; Target: 40%"),
        (None, "Policy > Limits", "text", None, " ".join(FILLER)),
    ]
    plain = "Caf\xe9 rules are short.\r\nThey stay so.\r\n\r\n" + " ".join(FILLER)
    assert kind_of("a.txt", plain.encode("cp1252")) == "txt"
    assert read("txt", plain.encode("cp1252")).passages[0].text == (
        "Caf\xe9 rules are short. They stay so.\n" + " ".join(FILLER)
    )


@pytest.mark.proves("T-DOC-02", "M8.18")
def test_no_passage_is_longer_than_two_hundred_words_and_no_word_is_lost() -> None:
    sentences = [f"Sentence number {n} says that the limit is {n} percent." for n in range(90)]
    found = read("txt", (" ".join(sentences) + "\n\n" + "word " * 450).encode())
    assert max(len(p.text.split()) for p in found.passages) <= 200
    joined = " ".join(p.text for p in found.passages).split()
    assert joined == " ".join(sentences).split() + ["word"] * 450


# --- text that is not used


@pytest.mark.proves("T-DOC-04", "M8.18")
def test_what_does_not_count_as_usable_is_marked() -> None:
    def page(number: int, *lines: files.PdfLine | str) -> list[files.PdfLine | str]:
        return ["Example Company policy", "", *lines, "", f"Page {number} of 5"]

    data = files.pdf(
        [
            page(
                1,
                "Contents",
                "Approval ..... 2",
                "Review ..... 3",
                "Release ..... 4",
                "Notes ... 5",
            ),
            page(2, ("Approval", 16.0), *FILLER),
            page(3, ("Review", 16.0), "Two people review every pull request, without exception."),
            page(4, ("Release", 16.0), " ".join(FILLER), "", "Watch it for 30 minutes."),
            page(5, ("References", 16.0), "Smith, A. A book about changes. 2020."),
        ]
    )
    found = read("pdf", data)
    used = [p.text for p in found.passages if p.left_out is None]
    assert used == [
        " ".join(FILLER),
        "Two people review every pull request, without exception.",
        "Watch it for 30 minutes.",
    ]
    marks = [(p.page, p.left_out) for p in found.passages if p.left_out]
    assert marks == [
        (1, "contents"),
        *[(n, "repeated") for n in (1, 2, 3)],
        *[(4, "repeated"), (4, "repeated")],
        *[(5, "references"), (5, "repeated")],
    ]
    # Counted by hand: 14 + 13, 8 and 5.
    assert sum(len(text.split()) for text in used) == 27 + 8 + 5


def test_a_chart_keeps_its_numbers_and_is_marked() -> None:
    """The years come back on every page, and only the last number is the number of the page."""
    chart = ["2025", "", "66.6", "", "2026", "", "72.2"]
    pages = [[*chart, "", str(number)] for number in (1, 2, 3)]
    found = read("pdf", files.pdf([*pages, [*FILLER, "", *chart]]))
    assert shown(found) == [
        *[
            row
            for page in (1, 2, 3)
            for row in (
                (page, None, "table", None, "2025 66.6 2026 72.2"),
                (page, None, "text", "repeated", str(page)),
            )
        ],
        (4, None, "text", None, " ".join(FILLER)),
        (4, None, "table", None, "2025\n66.6\n2026\n72.2"),
    ]


def test_a_paragraph_in_large_letters_is_not_a_heading() -> None:
    large = [(f"These words go on and on over line {n} of the page", 16.0) for n in range(4)]
    found = read("pdf", files.pdf([[("Notice", 24.0), "", *large, "", *FILLER, *FILLER]]))
    assert {p.heading for p in found.passages} == {"Notice"}
    assert "over line 3 of the page" in found.passages[0].text


def test_a_table_of_rising_numbers_is_not_a_contents_page() -> None:
    rows = ["Plan A costs 40 and pays 90", "Plan B costs 90 and pays 20"] * 3
    assert all(p.left_out is None for p in read("pdf", files.pdf([rows + FILLER])).passages)


# --- states and reasons


def test_a_half_scanned_file_lists_what_is_missing() -> None:
    data = files.pdf([list(FILLER), [], ["Figure 2"], []], pictures=(3, 4))
    found = read("pdf", data)
    assert found.state == "part_read"
    assert found.missing == (
        {"page": 3, "why": "picture_only"},
        {"page": 4, "why": "picture_only"},
    )


@pytest.mark.parametrize(
    ("kind", "data", "problem"),
    [
        ("pdf", files.pdf([[], []], pictures=(1, 2)), "no_text"),
        ("pdf", files.pdf([["Only a few words here."]]), "too_little"),
        ("pdf", b"%PDF-1.7\nnot really", "damaged"),
        ("pdf", files.locked(files.pdf([list(FILLER)]), "secret"), "password"),
        ("docx", b"PK\x03\x04 word/document.xml", "damaged"),
        ("pptx", b"PK\x03\x04 ppt/presentation.xml", "damaged"),
        ("pdf", files.pdf([["x"]] * 1001), "too_large"),
    ],
)
def test_a_file_that_cannot_be_used_says_why(kind: reader.Kind, data: bytes, problem: str) -> None:
    found = read(kind, data)
    assert (found.state, found.problem, found.passages) == ("not_added", problem, ())


def test_a_cut_off_pdf_ends_with_an_answer() -> None:
    whole = files.pdf([list(FILLER)] * 5)
    for part in (0.3, 0.6, 0.9):
        assert read("pdf", whole[: int(len(whole) * part)]).state in ("not_added", "ready")


def test_a_pdf_that_only_limits_printing_can_be_read() -> None:
    assert read("pdf", files.locked(files.pdf([list(FILLER)]), "")).state == "ready"


@pytest.mark.parametrize(
    ("name", "data", "problem"),
    [
        ("a.pdf", b"", "too_little"),
        ("a.pdf", b"x" * (reader.LARGEST + 1), "too_large"),
        ("a.exe", b"MZ\0\0", "unknown_kind"),
        ("a.pdf", b"Just words", "unknown_kind"),
        ("a.txt", b"PK\x03\x04\0 other zip", "unknown_kind"),
        ("a.docx", b"\xd0\xcf\x11\xe0" + "EncryptedPackage".encode("utf-16-le"), "password"),
        ("a.doc", b"\xd0\xcf\x11\xe0\0", "unknown_kind"),
    ],
)
def test_a_file_is_refused_before_it_is_stored(name: str, data: bytes, problem: str) -> None:
    with pytest.raises(RefusedFileError, match=problem):
        kind_of(name, data)


# --- harmful files


@pytest.mark.proves("T-DOC-11")
def test_a_file_that_unpacks_to_too_much_is_refused() -> None:
    out = io.BytesIO()
    with (
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package,
        package.open("word/document.xml", "w", force_zip64=True) as part,
    ):
        for _ in range(501):
            part.write(b" " * 1_000_000)
    assert len(out.getvalue()) < 1_000_000
    assert read("docx", out.getvalue()).problem == "too_large"


@pytest.mark.proves("T-DOC-11")
def test_a_file_that_points_outside_opens_nothing() -> None:
    """An address and a local file, asked for inside the text of a Word file."""

    def fill(document: Any) -> None:
        for words in ("Before HERE", *FILLER):
            document.add_paragraph(words)

    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(0.5)
        port = server.getsockname()[1]
        heads = (
            f'<!DOCTYPE d [<!ENTITY x SYSTEM "http://127.0.0.1:{port}/">]>',
            '<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/hostname">]>',
        )
        for head in heads:

            def change(xml: bytes, head: str = head) -> bytes:
                start = xml.index(b"<w:document")
                body = xml[start:].replace(b"HERE", b"&x;")
                return xml[:start] + head.encode() + body

            data = files.word(fill)
            found = read("docx", files.change_part(data, "word/document.xml", change))
            assert found.passages[0].text.splitlines() == ["Before", *FILLER]
        with pytest.raises(TimeoutError):
            server.accept()


def test_a_reader_that_hangs_is_stopped() -> None:
    assert read("txt", b"word " * 100, seconds=0.01).problem == "took_too_long"


def test_the_reader_sees_no_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """The process that opens the file is started with an empty environment."""
    monkeypatch.setenv("MODEL_KEY", "a-made-up-key")
    seen: list[Any] = []

    def run(command: list[str], **more: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append(more["env"])
        return subprocess.CompletedProcess(command, 1, b"", b"")

    monkeypatch.setattr(subprocess, "run", run)
    assert read("txt", b"words").problem == "damaged"
    assert seen == [{}]


def test_a_small_file_with_millions_of_words_is_not_added() -> None:
    found = reader.read("txt", ("word " * 9 + "end.\n\n").encode() * 50_001)
    assert (found.state, found.problem, found.passages) == ("not_added", "too_large", ())
