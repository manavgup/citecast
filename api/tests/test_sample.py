"""M2.9: the sample episode's master playlist reads back in order."""

import json
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, text

from api.episodes import sample
from api.playback.order_keys import first_keys
from api.playback.playlist import PlaylistItem, read_items

pytestmark = pytest.mark.proves("M2.9")


def master(db: Connection, version: UUID) -> list[PlaylistItem]:
    query = "select id from branch where episode_version_id = :v and listener_id is null"
    return read_items(db, db.execute(text(query), {"v": version}).scalar_one())


def test_it_reads_back_as_it_was_written(db: Connection) -> None:
    """Compared with the raw file, not with the code that loaded it."""
    raw = json.loads(sample.FILE.read_text(encoding="utf-8"))
    version = sample.load(db, sample.read())
    expected = [
        (number, segment["speaker"], sentence[0], sentence[1:])
        for number, chapter in enumerate(raw["chapters"], 1)
        for segment in chapter["segments"]
        for sentence in segment["sentences"]
    ]
    actual = [
        (item.chapter, item.speaker_id, " ".join(sentence["words"]), sentence["citations"])
        for item in master(db, version)
        for sentence in item.sentences
    ]
    assert actual == expected
    titles = "select title from chapter where episode_version_id = :v order by number"
    assert list(db.execute(text(titles), {"v": version}).scalars()) == [
        chapter["title"] for chapter in raw["chapters"]
    ]


def test_it_has_what_the_player_needs() -> None:
    episode = sample.read()
    assert len(episode.chapters) == 3
    assert {s.speaker for c in episode.chapters for s in c.segments} == {"host_a", "host_b"}
    assert len(episode.links) == 1
    assert "AI-generated" in episode.chapters[0].segments[0].sentences[0][0]


def test_loading_again_changes_nothing_and_an_edit_is_a_new_version(db: Connection) -> None:
    episode = sample.read()
    first = sample.load(db, episode)
    before = master(db, first)
    assert sample.load(db, episode) == first
    edited = episode.model_copy(deep=True)
    edited.chapters[0].segments[0].sentences[0][0] = "A new opening."
    second = sample.load(db, edited)
    assert second != first
    assert master(db, first) == before
    query = "select number from episode_version where id in (:a, :b) order by number"
    assert list(db.execute(text(query), {"a": first, "b": second}).scalars()) == [1, 2]
    published = "select published_at is not null from episode_version where id = :v"
    assert db.execute(text(published), {"v": second}).scalar() is True


@pytest.mark.parametrize(
    ("old", "new"),
    [('"p1"]', '"p99"]'), ('"host_b"', '"host_c"'), ('"c1-02"', '"c1-01"'), ('"c3-05" }', '"x" }')],
)
def test_a_broken_sample_is_refused(tmp_path: Path, old: str, new: str) -> None:
    text_ = sample.FILE.read_text(encoding="utf-8")
    assert old in text_
    file = tmp_path / "bad.json"
    file.write_text(text_.replace(old, new, 1))
    with pytest.raises(ValueError):
        sample.read(file)


@pytest.mark.parametrize("count", [0, 1, 62, 63, 5000])
def test_order_keys_sort_and_leave_room(count: int) -> None:
    keys = first_keys(count)
    assert len(set(keys)) == count
    assert keys == sorted(keys, key=str.encode)
    assert all(key[-1] not in "0z" for key in keys)
