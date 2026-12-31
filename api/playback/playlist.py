"""Reads a playlist in playing order."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text


@dataclass(frozen=True)
class PlaylistItem:
    id: UUID
    chapter: int
    segment_version_id: UUID
    speaker_id: str
    origin: str
    first_sentence: int
    end_sentence: int
    question_id: UUID | None
    segment_sentences: list[dict[str, Any]]

    @property
    def sentences(self) -> list[dict[str, Any]]:
        """Only the sentences that this item plays."""
        return self.segment_sentences[self.first_sentence : self.end_sentence]


def read_items(connection: Connection, branch_id: UUID) -> list[PlaylistItem]:
    rows = connection.execute(
        text("""
            select i.id, i.chapter, i.segment_version_id, s.speaker_id, s.origin,
                   i.first_sentence, i.end_sentence, i.question_id, s.sentences
            from playlist_item i join segment_version s on s.id = i.segment_version_id
            where i.branch_id = :branch
            order by i.order_key
        """),
        {"branch": branch_id},
    )
    return [PlaylistItem(*row) for row in rows]
