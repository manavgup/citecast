"""Reads a playlist in playing order."""

from uuid import UUID

from sqlalchemy import Connection, text

from api.playback.model import Item, Segment, Sentence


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
        if row.segment_id not in segments:
            segments[row.segment_id] = Segment(
                row.segment_id,
                row.speaker_id,
                row.origin,
                tuple(
                    Sentence(s["id"], tuple(s["words"]), tuple(s["citations"]))
                    for s in row.sentences
                ),
            )
        items.append(
            Item(
                row.id,
                row.order_key,
                row.chapter,
                segments[row.segment_id],
                row.first_sentence,
                row.end_sentence,
                row.question_id,
            )
        )
    return tuple(items)
