"""A playlist in memory. The operations on it are plain functions, with no database."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

Origin = Literal["script", "acknowledgement", "answer", "bridge"]


@dataclass(frozen=True)
class Sentence:
    id: str
    words: tuple[str, ...]
    citations: tuple[str, ...] = ()


@dataclass(frozen=True)
class Segment:
    """One segment version. It never changes."""

    id: UUID
    speaker_id: str
    origin: Origin
    sentences: tuple[Sentence, ...]


@dataclass(frozen=True)
class Item:
    """A segment version, and which of its sentences to play: first to end, without end."""

    id: UUID
    order_key: str
    chapter: int
    segment: Segment
    first: int
    end: int
    question_id: UUID | None = None

    @property
    def sentences(self) -> tuple[Sentence, ...]:
        return self.segment.sentences[self.first : self.end]


@dataclass(frozen=True)
class Position:
    """A place that means the same word whatever is added, removed or re-voiced (BRN-002)."""

    segment_version_id: UUID
    sentence_id: str
    word: int


@dataclass(frozen=True)
class Question:
    id: UUID
    created_at: datetime
    anchor: Position
    spoken: bool = False
    parent_id: UUID | None = None


@dataclass(frozen=True)
class Playlist:
    """The items in playing order, and the questions that have been inserted."""

    items: tuple[Item, ...]
    questions: tuple[Question, ...] = ()

    def question(self, question_id: UUID | None) -> Question | None:
        return next((q for q in self.questions if q.id == question_id), None)

    def words(self) -> Iterator[tuple[Position, str]]:
        """Every word in playing order, with its position."""
        for item in self.items:
            for sentence in item.sentences:
                for number, word in enumerate(sentence.words):
                    yield Position(item.segment.id, sentence.id, number), word
