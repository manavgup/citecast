"""Reads the claims in a document, each with its exact quote and conditions (ES-05 section 3)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Connection

from workers.queue import Commit

Kind = Literal["concept", "step", "technical_detail", "outcome", "number", "decision", "obligation"]
# Called in the commit of the last batch, with the document version whose claims are now complete.
WHEN_READ: list[Callable[[Connection, UUID], None]] = []


@dataclass(frozen=True)
class Condition:
    text: str
    quote_id: UUID


@dataclass(frozen=True)
class Claim:
    id: UUID
    document_version_id: UUID
    document: str
    passage_id: UUID
    passage: str  # the whole text of the passage
    passage_kind: Literal["text", "table", "notes"]
    document_kind: str  # "pdf" and so on
    heading: str | None
    page: int | None
    statement: str
    quote_id: UUID
    quote: str
    kind: Kind
    must_keep: bool
    conditions: tuple[Condition, ...]


def queue_claims(connection: Connection, version: UUID) -> bool:
    """Starts reading the claims of a document version. True if they have all been read already."""
    raise NotImplementedError


def progress(connection: Connection, versions: Sequence[UUID]) -> tuple[int, int]:
    """Batches done and batches in all, for "Reading your documents: 4 of 12 parts"."""
    raise NotImplementedError


def extract_claims(payload: dict[str, Any]) -> Commit:
    """The background job for one batch of passages."""
    raise NotImplementedError


def read_claims(connection: Connection, versions: Sequence[UUID]) -> list[Claim]:
    """The claims that the present model found, in reading order. The caller checks the rights."""
    raise NotImplementedError


def misquoted(connection: Connection, version: UUID) -> bool:
    """More than one in five claims was thrown away, because its quote was not in the text."""
    raise NotImplementedError
