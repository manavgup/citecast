"""M3.4: removing a question leaves the playlist as if it had never been asked."""

from dataclasses import replace

import pytest

from api.playback.model import Playlist
from api.playback.operations import HasFollowupsError, insert, remove
from api.playback.order_keys import keys_between
from api.tests.playlists import answer, ask, at, script


def content(playlist: Playlist) -> list[tuple[object, ...]]:
    """Everything but the item IDs and order keys, which may change."""
    return [(i.chapter, i.segment, i.first, i.end, i.question_id) for i in playlist.items]


@pytest.mark.proves("T-BRN-06", "M3.4")
def test_a_question_with_two_followups() -> None:
    original = script([4, 2], [3])
    first = ask(at(original.items[0], 2), 1)
    playlist = insert(original, first, answer())
    for minute in (2, 3):
        followup = ask(at(original.items[1], 1), minute, parent=first.id)
        playlist = insert(playlist, followup, answer(followup=True))
    with pytest.raises(HasFollowupsError) as refused:
        remove(playlist, first.id)
    assert refused.value.count == 2
    after = remove(playlist, first.id, include_followups=True)
    assert content(after) == content(original)
    assert after.questions == ()


@pytest.mark.proves("M3.4")
def test_removing_one_followup_keeps_the_rest_of_the_thread() -> None:
    playlist = script([4])
    line = playlist.items[0]
    q = ask(at(line, 2), 1)
    a, b = ask(at(line, 3), 2, parent=q.id), ask(at(line, 3), 3, parent=q.id)
    under_a = ask(at(line, 4), 4, parent=a.id)
    with_b = insert(insert(playlist, q, answer()), b, answer(followup=True))
    everything = insert(with_b, a, answer(followup=True))
    everything = insert(everything, under_a, answer(followup=True))
    with pytest.raises(HasFollowupsError):
        remove(everything, a.id)
    assert content(remove(everything, a.id, include_followups=True)) == content(with_b)


@pytest.mark.proves("M3.4")
def test_sentences_join_only_when_nothing_is_left_between_them() -> None:
    original = script([4])
    line = original.items[0]
    one, two, three = ask(at(line, 2), 1), ask(at(line, 2), 2), ask(at(line, 3), 3)
    playlist = original
    for question in (one, two, three):
        playlist = insert(playlist, question, answer())

    def ranges(p: Playlist) -> list[tuple[int, int]]:
        return [(i.first, i.end) for i in p.items if i.question_id is None]

    assert ranges(playlist) == [(0, 2), (2, 3), (3, 4)]
    playlist = remove(playlist, one.id)
    assert ranges(playlist) == [(0, 2), (2, 3), (3, 4)]
    playlist = remove(playlist, two.id)
    assert ranges(playlist) == [(0, 3), (3, 4)]
    assert content(remove(playlist, three.id)) == content(original)


@pytest.mark.proves("M3.4")
def test_a_question_that_is_not_there() -> None:
    playlist = script([2])
    with pytest.raises(ValueError, match="not in the playlist"):
        remove(playlist, ask(at(playlist.items[0], 1), 1).id)


@pytest.mark.proves("M3.4")
def test_ranges_that_do_not_touch_are_not_joined() -> None:
    playlist = script([4])
    question = ask(at(playlist.items[0], 2), 1)
    parted = insert(playlist, question, answer())
    gap = replace(parted.items[-1], first=3)
    after = remove(replace(parted, items=(*parted.items[:-1], gap)), question.id)
    assert [(i.first, i.end) for i in after.items] == [(0, 2), (3, 4)]


@pytest.mark.proves("M3.4")
def test_one_line_across_two_chapters_stays_in_both() -> None:
    playlist = script([4], [2])
    line, later = playlist.items
    keys = keys_between(line.order_key, later.order_key, 1)
    halves = (
        replace(line, end=2),
        replace(line, id=later.segment.id, first=2, chapter=2, order_key=keys[0]),
    )
    original = replace(playlist, items=(*halves, later))
    question = ask(at(later, 1), 1)
    after = remove(insert(original, question, answer()), question.id)
    assert content(after) == content(original)
