"""M3.1: positions are read, compared and found."""

import pytest

from api.playback.model import Position
from api.playback.operations import insert
from api.playback.positions import Place, compare, find, word_at
from api.tests.playlists import answer, ask, at, script

pytestmark = pytest.mark.proves("M3.1")


def test_first_and_last_word_of_every_sentence() -> None:
    playlist = script([3, 1], [2])
    playlist = insert(playlist, ask(at(playlist.items[0], 2), 1), answer())
    found = 0
    for item in playlist.items:
        for sentence in item.sentences:
            for word in (0, len(sentence.words) - 1):
                position = Position(item.segment.id, sentence.id, word)
                assert word_at(playlist, position) == sentence.words[word]
                found += 1
    assert found == 2 * (6 + 5)


def test_a_position_follows_its_sentence_across_a_split() -> None:
    playlist = script([4])
    third = at(playlist.items[0], 3, 1)
    assert find(playlist, third) == Place(0, 2, 1)
    after = insert(playlist, ask(at(playlist.items[0], 2), 1), answer())
    assert find(after, third) == Place(5, 2, 1)
    assert word_at(after, third) == word_at(playlist, third)


def test_order_is_playing_order() -> None:
    playlist = script([2], [2])
    words = [position for position, _ in playlist.words()]
    for a, first in enumerate(words):
        for b, second in enumerate(words):
            result = compare(playlist, first, second)
            assert result is not None and (result > 0) - (result < 0) == (a > b) - (a < b)


@pytest.mark.parametrize(("sentence", "word"), [(9, 0), (1, 2), (1, -1)])
def test_a_place_that_is_not_there(sentence: int, word: int) -> None:
    playlist, other = script([2]), script([2])
    missing = at(playlist.items[0], sentence, word)
    assert find(playlist, missing) is None and word_at(playlist, missing) is None
    assert compare(playlist, missing, at(playlist.items[0], 1)) is None
    assert find(playlist, at(other.items[0], 1)) is None
