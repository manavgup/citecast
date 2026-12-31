"""Order keys: there is always room for one more, and they are written again when long."""

import random

import pytest

from api.playback.operations import LONGEST_KEY, insert
from api.playback.order_keys import first_keys, key_between, keys_between
from api.tests.playlists import answer, ask, at, script

pytestmark = pytest.mark.proves("M3.2")


@pytest.mark.parametrize("place", ["start", "end", "middle", "after first", "random"])
def test_five_hundred_keys_in_one_place(place: str) -> None:
    keys, pick = first_keys(2), random.Random(1)  # noqa: S311
    for _ in range(500):
        number = {
            "start": 0,
            "end": len(keys),
            "middle": len(keys) // 2,
            "after first": 1,
            "random": pick.randint(0, len(keys)),
        }[place]
        before = keys[number - 1] if number else None
        after = keys[number] if number < len(keys) else None
        keys.insert(number, key_between(before, after))
        assert keys[number][-1] != "0"
    assert keys == sorted(set(keys), key=str.encode)


def test_several_keys_fit_in_the_smallest_gap() -> None:
    keys = keys_between("a", "aV", 9)
    assert len(keys) == 9
    assert ["a", *keys, "aV"] == sorted({"a", *keys, "aV"}, key=str.encode)
    assert keys_between(None, None, 0) == []


@pytest.mark.parametrize(("before", "after"), [("b", "a"), ("a", "a"), ("a", "a0"), (None, "0")])
def test_keys_with_no_room_between_are_refused(before: str | None, after: str) -> None:
    with pytest.raises(ValueError):
        key_between(before, after)


def test_long_keys_are_written_again_and_items_keep_their_ids() -> None:
    playlist = script([2])
    line, rewritten = playlist.items[0], False
    for minute in range(400):
        before = {item.id: item.order_key for item in playlist.items}
        # Each new question was asked before the others, so it always goes first.
        playlist = insert(playlist, ask(at(line, 1), 400 - minute), answer())
        keys = {item.id: item.order_key for item in playlist.items}
        assert max(map(len, keys.values())) <= LONGEST_KEY
        if minute:
            assert before.keys() <= keys.keys()
            rewritten |= any(before[item] != keys[item] for item in before)
    assert rewritten
