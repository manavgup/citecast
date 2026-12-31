"""Reads a playlist in playing order."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from api.playback.model import Item, Segment, Sentence


def _segment(key: UUID, row: Any) -> Segment:
    sentences = (Sentence(s["id"], tuple(s["words"]), tuple(s["citations"])) for s in row.sentences)
    return Segment(key, row.speaker_id, row.origin, tuple(sentences))


def read_segments(connection: Connection, segments: Sequence[UUID]) -> list[Segment]:
    """In the order asked for."""
    query = "select id, speaker_id, origin, sentences from segment_version where id = any(:ids)"
    rows = connection.execute(text(query), {"ids": list(segments)})
    found = {row.id: _segment(row.id, row) for row in rows}
    return [found[key] for key in segments]


def read_items(connection: Connection, branch_id: UUID) -> tuple[Item, ...]:
    rows = connection.execute(
        text("""
            select i.id, i.order_key, i.chapter, i.first_sentence, i.end_sentence, i.question_id,
                   s.id as segment_id, s.speaker_id, s.origin, s.sentences
            from playlist_item i join segment_version s on s.id = i.segment_version_id
            where i.branch_id = :branch
            order by i.order_key
        """),
        {"branch": branch_id},
    )
    segments: dict[UUID, Segment] = {}
    items: list[Item] = []
    for row in rows:
        segment = segments.setdefault(row.segment_id, _segment(row.segment_id, row))
        items.append(
            Item(
                row.id,
                row.order_key,
                row.chapter,
                segment,
                row.first_sentence,
                row.end_sentence,
                row.question_id,
            )
        )
    return tuple(items)
