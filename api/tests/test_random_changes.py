"""M3.5: after any sequence of changes, the rules in ES-02 section 5 still hold.

The expected playlist is built here from the list of questions, in a different way from the code
under test: every question is sorted into its place from scratch, instead of being inserted.
"""

import random
from collections.abc import Iterator

import pytest

from api.playback.model import Item, Playlist, Position, Question, Segment
from api.playback.operations import Answer, change_voices, insert, remove
from api.playback.order_keys import DIGITS
from api.playback.positions import word_at
from api.tests.playlists import answer, ask, script

SEQUENCES = 1000
STEPS = 12


class Expected:
    """The simplest possible model: the script's sentences, and a list of questions."""

    def __init__(self, original: Playlist) -> None:
        self.sentences = [(i.segment, n, i.chapter) for i in original.items for n in range(i.end)]
        self.asked: list[tuple[int, int, Question, Answer]] = []

    def boundary(self, question: Question) -> tuple[int, int]:
        """How many script sentences play before it, and its chapter."""
        for number, (segment, sentence, chapter) in enumerate(self.sentences):
            here = question.anchor
            if (segment.id, segment.sentences[sentence].id) == (
                here.segment_version_id,
                here.sentence_id,
            ):
                return (number if question.spoken else number + 1), chapter
        raise AssertionError("The anchor is not in the script")

    def add(self, question: Question, said: Answer) -> None:
        number, chapter = (0, 0) if question.parent_id else self.boundary(question)
        self.asked.append((number, chapter, question, said))

    def drop(self, question: Question) -> None:
        for _, _, child, _ in list(self.asked):
            if child.parent_id == question.id:
                self.drop(child)
        self.asked = [entry for entry in self.asked if entry[2].id != question.id]

    def thread(self, question: Question, said: Answer) -> Iterator[Segment]:
        yield from (*said.acknowledgement, *said.answer)
        children = [entry for entry in self.asked if entry[2].parent_id == question.id]
        for _, _, child, words in sorted(children, key=lambda entry: entry[2].created_at):
            yield from self.thread(child, words)
        if said.bridge:
            yield said.bridge

    def lines(self) -> list[tuple[Segment, int]]:
        """Every sentence that should play, in order."""
        result: list[tuple[Segment, int]] = []
        for number in range(len(self.sentences) + 1):
            here = [e for e in self.asked if e[2].parent_id is None and e[0] == number]
            for _, _, question, said in sorted(here, key=lambda e: (e[1], e[2].created_at)):
                for segment in self.thread(question, said):
                    result += [(segment, n) for n in range(len(segment.sentences))]
            if number < len(self.sentences):
                result.append(self.sentences[number][:2])
        return result


def check(playlist: Playlist, expected: Expected, original: Playlist) -> None:
    lines = [(i.segment, n) for i in playlist.items for n in range(i.first, i.end)]
    assert lines == expected.lines()
    # 1. Script intact
    spoken = [
        (i.segment, n) for i in playlist.items for n in range(i.first, i.end) if not i.question_id
    ]
    assert spoken == [(s, n) for s, n, _ in expected.sentences]
    # 3. Threads together, with the bridge last
    for run in threads(playlist):
        assert [i.segment.origin for i in run].count("bridge") == 1
        assert run[-1].segment.origin == "bridge"
    # 5. No empty items, and none that should have been joined
    assert all(item.first < item.end for item in playlist.items)
    for a, b in zip(playlist.items, playlist.items[1:], strict=False):
        assert not (a.segment.id == b.segment.id and a.end == b.first)
    # Keys, IDs and chapters
    keys = [item.order_key for item in playlist.items]
    assert keys == sorted(set(keys), key=str.encode)
    assert all(set(key) <= set(DIGITS) and key[-1] != "0" for key in keys)
    assert len({item.id for item in playlist.items}) == len(playlist.items)
    chapters = [item.chapter for item in playlist.items]
    assert chapters == sorted(chapters)


def threads(playlist: Playlist) -> list[list[Item]]:
    """Runs of inserted items, cut after each bridge."""
    runs: list[list[Item]] = []
    run: list[Item] = []
    for item in playlist.items:
        if item.question_id:
            run.append(item)
            if item.segment.origin == "bridge":
                runs.append(run)
                run = []
        else:
            assert run == [], "A thread was cut by the script"
    return runs


def one_sequence(seed: int, speakers: int) -> int:
    pick = random.Random(seed)  # noqa: S311
    chapters = [
        [pick.randint(1, 5) for _ in range(pick.randint(1, 3))] for _ in range(pick.randint(1, 3))
    ]
    original = script(*chapters, speakers=speakers)
    playlist, expected = original, Expected(original)
    words = list(original.words())
    voices = {f"host_{n}": f"voice_{n}" for n in range(speakers)}
    saved: dict[Position, str] = dict(pick.sample(words, min(5, len(words))))
    minutes = pick.sample(range(1000), STEPS)  # answers finish in any order
    changes = 0
    for minute in minutes:
        asked = list(playlist.questions)
        action = pick.random()
        if action < 0.65 or not asked:
            parent = pick.choice(asked) if asked and pick.random() < 0.4 else None
            question = ask(
                pick.choice(words)[0],
                minute,
                spoken=pick.random() < 0.5,
                parent=parent.id if parent else None,
            )
            said = answer(followup=parent is not None, sentences=pick.randint(1, 3))
            playlist = insert(playlist, question, said)
            expected.add(question, said)
            new = said.answer[0]
            saved[Position(new.id, "s1", 1)] = new.sentences[0].words[1]
        elif action < 0.9:
            question = pick.choice(asked)
            playlist = remove(playlist, question.id, include_followups=True)
            expected.drop(question)
        else:
            before = playlist
            names = list(voices.values())
            pick.shuffle(names)
            voices = change_voices(voices, dict(zip(voices, names, strict=True)))
            assert playlist == before
        changes += 1
        check(playlist, expected, original)
        present = {(s.id, s.sentences[n].id) for s, n in expected.lines()}
        for position, word in saved.items():
            there = (position.segment_version_id, position.sentence_id) in present
            assert word_at(playlist, position) == (word if there else None)
    return changes


@pytest.mark.proves("T-BRN-02", "M3.5")
def test_a_thousand_random_sequences() -> None:
    assert sum(one_sequence(seed, speakers=2) for seed in range(SEQUENCES)) == SEQUENCES * STEPS


@pytest.mark.proves("T-BRN-13", "M3.5")
def test_a_thousand_random_sequences_with_four_speakers() -> None:
    total = sum(one_sequence(seed, speakers=4) for seed in range(SEQUENCES, 2 * SEQUENCES))
    assert total == SEQUENCES * STEPS


@pytest.mark.proves("T-BRN-13", "M3.5")
def test_one_to_four_speakers_each_with_their_own_voice() -> None:
    two = {"a": "warm", "b": "bright"}
    assert change_voices(two, {"a": "bright", "b": "warm"}) == {"a": "bright", "b": "warm"}
    for wrong in ({"a": "warm"}, {"a": "warm", "b": "warm"}, two | {"c": "calm"}):
        with pytest.raises(ValueError):
            change_voices(two, wrong)
    five = {f"s{n}": f"v{n}" for n in range(5)}
    for wrong in ({}, five):
        with pytest.raises(ValueError):
            change_voices(wrong, wrong)
