"""M2.9: the sample episode's master playlist reads back in order."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text

from api.episodes import sample
from api.playback.model import Item
from api.playback.order_keys import first_keys
from api.playback.playlist import read_items
from api.tests import sample as rows

pytestmark = pytest.mark.proves("M2.9")


def master(db: Connection, version: UUID) -> tuple[Item, ...]:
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
        (item.chapter, item.segment.speaker_id, " ".join(s.words), list(s.citations))
        for item in master(db, version)
        for s in item.sentences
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


@pytest.mark.proves("T-PLY-18", "M6.17")
def test_the_first_spoken_line_says_the_episode_is_ai_generated(tmp_path: Path) -> None:
    for file in sample.FILES:
        episode = sample.read(file)
        first = episode.chapters[0].segments[0].sentences[0][0]
        assert "AI-generated" in first
    text_ = sample.FILE.read_text(encoding="utf-8")
    opening = "This is an AI-generated episode, made from an example change policy."
    assert opening in text_
    file = tmp_path / "unlabelled.json"
    file.write_text(
        text_.replace(opening, "This episode is made from an example change policy.", 1)
    )
    with pytest.raises(ValueError, match="AI-generated"):
        sample.read(file)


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
    [
        ('"Yes."', '" "'),
        ('["Yes."], ', "[], "),
        ('"p1"]', '"p99"]'),
        ('"host_b"', '"host_c"'),
        ('"c1-02"', '"c1-01"'),
        ('"c3-05" }', '"x" }'),
    ],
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


def test_items_come_back_in_key_order_not_in_the_order_they_were_added(db: Connection) -> None:
    episode = rows.episode(db, published=False)
    db.execute(text("delete from playlist_item where branch_id = :b"), {"b": episode.master})
    for key in ("aV", "0V", "ZV", "zV", "1V"):
        rows.item(db, episode.master, rows.segment(db, speaker_id=key), order_key=key)
    order = [item.segment.speaker_id for item in read_items(db, episode.master)]
    assert order == ["0V", "1V", "ZV", "aV", "zV"]


def test_going_back_to_an_older_text_publishes_it_again(db: Connection) -> None:
    first = sample.read()
    edited = first.model_copy(update={"title": "Edited"})
    ids = [sample.load(db, version) for version in (first, edited, first)]
    assert len(set(ids)) == 3
    query = "select title from episode_version order by number desc limit 1"
    assert db.execute(text(query)).scalar() == first.title
    note = first.model_copy(update={"about": "Another note"})
    assert sample.load(db, note) == ids[2]


def test_two_starts_at_once_add_it_once(engine: Engine) -> None:
    def load(_: int) -> UUID:
        with engine.begin() as connection:
            return sample.load(connection, sample.read())

    try:
        with ThreadPoolExecutor(4) as pool:
            assert len(set(pool.map(load, range(4)))) == 1
        with engine.connect() as connection:
            assert connection.execute(text("select count(*) from episode_version")).scalar() == 1
    finally:
        with engine.begin() as owner:
            owner.execute(text("truncate episode_version, segment_version cascade"))
