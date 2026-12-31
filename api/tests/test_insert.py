"""M3.2 and M3.3: where answers and follow-ups go."""

import itertools
from uuid import UUID

import pytest

from api.playback.model import Playlist, Question
from api.playback.operations import (
    AnchorNotFoundError,
    Answer,
    ParentNotFoundError,
    insert,
    question_at,
    remove,
)
from api.tests.playlists import answer, ask, at, script, segment, shape

Q = "q.acknowledgement q.acknowledgement q.answer q.bridge"


@pytest.mark.proves("T-BRN-07", "M3.2")
@pytest.mark.parametrize(
    ("sentence", "spoken", "expected"),
    [
        (1, False, f"A1-2 B1-1 {Q} B2-4 C1-2"),
        (2, False, f"A1-2 B1-2 {Q} B3-4 C1-2"),
        (4, False, f"A1-2 B1-4 {Q} C1-2"),
        (1, True, f"A1-2 {Q} B1-4 C1-2"),
        (2, True, f"A1-2 B1-1 {Q} B2-4 C1-2"),
        (4, True, f"A1-2 B1-3 {Q} B4-4 C1-2"),
    ],
)
def test_the_table_of_places(sentence: int, spoken: bool, expected: str) -> None:
    playlist = script([2, 4, 2])
    names = {i.segment.id: n for i, n in zip(playlist.items, "ABC", strict=True)}
    question = ask(at(playlist.items[1], sentence, 1), 1, spoken=spoken)
    after = insert(playlist, question, answer())
    assert shape(after, names | {question.id: "q"}) == expected


@pytest.mark.proves("T-BRN-07", "M3.2")
def test_the_start_and_the_end_of_the_episode() -> None:
    playlist = script([1])
    names = {playlist.items[0].segment.id: "A"}
    first = ask(at(playlist.items[0], 1), 1, spoken=True)
    last = ask(at(playlist.items[0], 1), 2)
    after = insert(insert(playlist, first, answer()), last, answer())
    expected = f"{Q.replace('q', 'f')} A1-1 {Q.replace('q', 'l')}"
    assert shape(after, names | {first.id: "f", last.id: "l"}) == expected


def roots(playlist: Playlist, names: dict[UUID, str]) -> list[str]:
    seen = [names[i.question_id] for i in playlist.items if i.question_id]
    return [name for name, _ in itertools.groupby(seen)]


@pytest.mark.proves("M3.2")
@pytest.mark.parametrize("order", list(itertools.permutations(range(4))))
def test_questions_at_the_same_place_play_in_the_order_they_were_asked(
    order: tuple[int, ...],
) -> None:
    """Typed after sentence 2 and spoken before sentence 3 are the same place (D-5)."""
    playlist = script([4])
    line = playlist.items[0]
    asked = [
        ask(at(line, 2), 1),
        ask(at(line, 3), 2, spoken=True),
        ask(at(line, 2), 3),
        ask(at(line, 3), 4, spoken=True),
    ]
    for number in order:
        playlist = insert(playlist, asked[number], answer())
    names = {question.id: str(n) for n, question in enumerate(asked)}
    assert roots(playlist, names) == ["0", "1", "2", "3"]
    scripts = [(i.first, i.end) for i in playlist.items if i.question_id is None]
    assert scripts == [(0, 2), (2, 4)]


@pytest.mark.proves("M3.2")
@pytest.mark.parametrize("early_first", [True, False])
def test_where_two_chapters_meet_the_earlier_chapter_goes_first(early_first: bool) -> None:
    """Even if the later chapter's question was asked first, so chapters never overlap."""
    playlist = script([2], [2])
    one, two = playlist.items
    opening = ask(at(two, 1), 1, spoken=True)
    ending = ask(at(one, 2), 2)
    for question in (opening, ending) if early_first else (ending, opening):
        playlist = insert(playlist, question, answer())
    assert roots(playlist, {opening.id: "opening", ending.id: "ending"}) == ["ending", "opening"]
    chapters = [item.chapter for item in playlist.items]
    assert chapters == sorted(chapters)


def conversation() -> tuple[Playlist, dict[str, Question]]:
    """q has follow-ups a and b. a has a follow-up of its own, c, asked last."""
    playlist = script([3])
    q = ask(at(playlist.items[0], 1), 1)
    playlist = insert(playlist, q, answer())
    during = next(i for i in playlist.items if i.segment.origin == "answer")
    a = ask(at(during, 1), 2, parent=q.id)
    assert question_at(playlist, a) == q.id
    b = ask(at(playlist.items[-1], 2), 3, parent=q.id)
    c = ask(at(playlist.items[-1], 3), 4, parent=a.id)
    return playlist, {"q": q, "a": a, "b": b, "c": c}


@pytest.mark.proves("T-BRN-08", "M3.3")
@pytest.mark.parametrize("order", ["abc", "acb", "bac"])
def test_followups_stay_in_their_thread_before_its_bridge(order: str) -> None:
    """a was asked during the answer and b after it. The order they finish in does not matter."""
    playlist, asked = conversation()
    script_id = playlist.items[0].segment.id
    for name in order:
        playlist = insert(playlist, asked[name], answer(followup=True))
    names = {script_id: "S"} | {question.id: name for name, question in asked.items()}

    def lines(name: str) -> str:
        return f"{name}.acknowledgement {name}.acknowledgement {name}.answer"

    expected = f"S1-1 {lines('q')} {lines('a')} {lines('c')} {lines('b')} q.bridge S2-3"
    assert shape(playlist, names) == expected


@pytest.mark.proves("M3.3")
def test_a_followup_needs_its_parent() -> None:
    playlist, asked = conversation()
    without = remove(playlist, asked["q"].id)
    with pytest.raises(ParentNotFoundError):
        insert(without, asked["b"], answer(followup=True))
    with pytest.raises(ParentNotFoundError):
        insert(playlist, asked["c"], answer(followup=True))


@pytest.mark.proves("M3.2")
def test_an_anchor_that_is_gone_and_one_inside_an_answer() -> None:
    playlist, asked = conversation()
    inside = asked["a"].anchor
    with pytest.raises(ValueError, match="must be a follow-up"):
        insert(playlist, ask(inside, 9), answer())
    gone = remove(playlist, asked["q"].id)
    with pytest.raises(AnchorNotFoundError):
        insert(gone, ask(inside, 9), answer())
    with pytest.raises(AnchorNotFoundError):
        question_at(gone, ask(inside, 9))


@pytest.mark.proves("M3.2")
def test_a_wrong_answer_is_refused() -> None:
    playlist = script([3])
    question = ask(at(playlist.items[0], 1), 1)
    good = answer()
    ack, body, bridge = good.acknowledgement, good.answer, good.bridge
    used = playlist.items[0].segment
    bad = [
        Answer((), body, bridge),
        Answer((*ack, segment("acknowledgement", 1)), body, bridge),
        Answer(ack, (), bridge),
        Answer(ack, body, None),
        Answer(body, body, bridge),
        Answer(ack, (segment("answer", 0),), bridge),
        Answer((ack[0], ack[0]), body, bridge),
        Answer(ack, (used,), bridge),
    ]
    for wrong in bad:
        with pytest.raises(ValueError):
            insert(playlist, question, wrong)
    after = insert(playlist, question, good)
    with pytest.raises(ValueError, match="already"):
        insert(after, question, answer())
    with pytest.raises(ValueError, match="only once"):
        insert(after, ask(at(playlist.items[0], 1), 2), good)
    with pytest.raises(ValueError, match="bridge"):
        insert(after, ask(at(playlist.items[0], 1), 3, parent=question.id), answer())
