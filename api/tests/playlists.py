"""Builds small playlists for tests."""

import itertools
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from api.playback.model import Item, Origin, Playlist, Position, Question, Segment, Sentence
from api.playback.operations import Answer
from api.playback.order_keys import first_keys

START = datetime(2026, 1, 1, tzinfo=UTC)
_names = itertools.count(1)


def segment(origin: Origin, sentences: int, speaker: str = "host_a") -> Segment:
    """Every word is different, so a mix-up cannot go unseen."""
    name = next(_names)
    return Segment(
        uuid4(),
        speaker,
        origin,
        tuple(
            Sentence(f"s{n}", (f"{name}.{n}.a", f"{name}.{n}.b")) for n in range(1, sentences + 1)
        ),
    )


def script(*chapters: list[int], speakers: int = 2) -> Playlist:
    """script([4, 2], [3]) has two chapters. The first has segments of 4 and 2 sentences."""
    lines = [(c, count) for c, counts in enumerate(chapters, 1) for count in counts]
    items = [
        Item(uuid4(), key, chapter, segment("script", count, f"host_{n % speakers}"), 0, count)
        for n, (key, (chapter, count)) in enumerate(zip(first_keys(len(lines)), lines, strict=True))
    ]
    return Playlist(tuple(items))


def at(item: Item, sentence: int, word: int = 0) -> Position:
    """sentence counts from 1, as in the spec's examples."""
    return Position(item.segment.id, f"s{sentence}", word)


def ask(
    anchor: Position, minute: int, *, spoken: bool = False, parent: UUID | None = None
) -> Question:
    return Question(uuid4(), START + timedelta(minutes=minute), anchor, spoken, parent)


def answer(*, followup: bool = False, sentences: int = 2) -> Answer:
    return Answer(
        (segment("acknowledgement", 1), segment("acknowledgement", 1)),
        (segment("answer", sentences),),
        None if followup else segment("bridge", 1),
    )


def shape(playlist: Playlist, names: dict[UUID, str]) -> str:
    """The playing order in short, such as "A1-2 [q ack ack answer bridge] A3-4"."""
    parts: list[str] = []
    for item in playlist.items:
        if item.question_id is None:
            parts.append(f"{names[item.segment.id]}{item.first + 1}-{item.end}")
        else:
            parts.append(f"{names[item.question_id]}.{item.segment.origin}")
    return " ".join(parts)
