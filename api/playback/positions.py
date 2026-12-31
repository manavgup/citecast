"""Finding and comparing places in a playlist (ES-02 section 4.2)."""

from dataclasses import dataclass

from api.playback.model import Playlist, Position


@dataclass(frozen=True, order=True)
class Place:
    """Where a position is now. It changes when the playlist does, so it is never stored."""

    item: int
    sentence: int  # within the segment, not within the item
    word: int


def find(playlist: Playlist, position: Position) -> Place | None:
    """None if that word is not in this playlist, for example because its answer was removed."""
    for number, item in enumerate(playlist.items):
        if item.segment.id != position.segment_version_id:
            continue
        for index in range(item.first, item.end):
            sentence = item.segment.sentences[index]
            if sentence.id == position.sentence_id:
                there = 0 <= position.word < len(sentence.words)
                return Place(number, index, position.word) if there else None
    return None


def word_at(playlist: Playlist, position: Position) -> str | None:
    place = find(playlist, position)
    if place is None:
        return None
    return playlist.items[place.item].segment.sentences[place.sentence].words[place.word]


def compare(playlist: Playlist, a: Position, b: Position) -> int | None:
    """Below 0 if a plays first, 0 if they are the same word, above 0 if b plays first."""
    first, second = find(playlist, a), find(playlist, b)
    if first is None or second is None:
        return None
    return (first > second) - (first < second)
