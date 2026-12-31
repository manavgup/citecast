"""Reads a file safely, and decides whether it can be used (ES-04 sections 4 and 5)."""

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from api.documents.passages import Kind as PassageKind
from api.documents.passages import LeftOut, Passage, usable_words

# Change it whenever the same file would give other passages.
VERSION = "1"
LARGEST = 50_000_000
SECONDS = 300
MOST_WORDS = 500_000  # about 1,000 full pages. A small file can hold millions
FEWEST_WORDS = 20
TOP = Path(__file__).resolve().parents[2]

Kind = Literal["pdf", "docx", "pptx", "md", "txt"]


class RefusedFileError(Exception):
    """The message is a code from ES-04 section 5."""


class _Passage(BaseModel):
    page: int | None
    heading: str | None
    kind: PassageKind
    text: str
    left_out: LeftOut | None


class _Missing(BaseModel):
    page: int
    why: str


class _Found(BaseModel):
    problem: str | None = None
    passages: list[_Passage] = []
    missing: list[_Missing] = []
    pages: int | None = None


@dataclass(frozen=True)
class Read:
    state: Literal["ready", "part_read", "not_added"]
    problem: str | None = None
    passages: tuple[Passage, ...] = ()
    missing: tuple[dict[str, int | str], ...] = ()
    pages: int | None = None

    def missing_json(self) -> str:
        return json.dumps(self.missing)


def kind_of(name: str, data: bytes) -> Kind:
    """From the content. Only for plain text does the name decide, because nothing else can."""
    if not data:
        raise RefusedFileError("too_little")
    if len(data) > LARGEST:
        raise RefusedFileError("too_large")
    if b"%PDF-" in data[:1024]:
        return "pdf"
    if data.startswith(b"PK"):
        # The names of the parts are readable in a zip file, even without opening it.
        if b"word/document.xml" in data:
            return "docx"
        if b"ppt/presentation.xml" in data:
            return "pptx"
    if "EncryptedPackage".encode("utf-16-le") in data:
        raise RefusedFileError("password")
    if b"\0" not in data:
        if re.search(r"\.(md|markdown)$", name, re.I):
            return "md"
        if re.search(r"\.txt$", name, re.I):
            return "txt"
    raise RefusedFileError("unknown_kind")


def read(kind: Kind, data: bytes, seconds: float = SECONDS) -> Read:
    """Never raises because of the file. A file that crashes its reader is simply not added."""
    command = [sys.executable, "-B", "-m", "api.documents.extract", kind]
    try:
        # No environment, so that a harmful file could find no key.
        done = subprocess.run(  # noqa: S603 - our own command, and the kind is from our list
            command, input=data, capture_output=True, cwd=TOP, env={}, timeout=seconds
        )
        found = _Found.model_validate_json(done.stdout)
    except subprocess.TimeoutExpired:
        return Read("not_added", "took_too_long")
    except ValidationError:
        return Read("not_added", "damaged")
    kept = tuple(Passage(**one.model_dump()) for one in found.passages)
    missing = tuple(one.model_dump() for one in found.missing)
    problem = found.problem
    if problem is None and sum(len(one.text.split()) for one in kept) > MOST_WORDS:
        problem = "too_large"
    if problem is None and usable_words(kept) < FEWEST_WORDS:
        problem = "no_text" if missing and not kept else "too_little"
    if problem:
        return Read("not_added", problem, (), missing, found.pages)
    return Read("part_read" if missing else "ready", None, kept, missing, found.pages)
