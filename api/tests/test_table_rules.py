"""M2.4 and M2.5: the database rejects rows that break the rules in ES-01, ES-02 and ES-03."""

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from api.tests import sample

M24 = pytest.mark.proves("M2.4")
M25 = pytest.mark.proves("M2.5")


@pytest.mark.parametrize(
    "bad",
    [
        {"first_sentence": 1, "end_sentence": 1},
        {"first_sentence": 2, "end_sentence": 1},
        {"first_sentence": -1},
        {"end_sentence": 4},
        {"chapter": 9},
        {"order_key": "m"},
        {"order_key": ""},
        {"segment_version_id": uuid4()},
    ],
)
@M24
def test_bad_playlist_items(db: Connection, bad: dict[str, Any]) -> None:
    rows = sample.episode(db, published=True)
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.item(db, rows.copy, rows.segment, **({"order_key": "z"} | bad))
    sample.item(db, rows.copy, rows.segment, order_key="z")


@M24
def test_order_keys_sort_by_byte(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    for key in ("b", "a", "Z"):
        sample.item(db, rows.copy, rows.segment, order_key=key)
    query = "select order_key from playlist_item where branch_id = :b order by order_key"
    assert list(db.execute(text(query), {"b": rows.copy}).scalars()) == ["Z", "a", "b", "m"]


@M24
def test_one_master_and_one_copy_for_each_listener(db: Connection) -> None:
    rows = sample.episode(db, published=False)
    listener = uuid4()
    row: dict[str, Any] = {"episode_version_id": rows.version, "voices": {"host_a": "warm"}}
    with pytest.raises(IntegrityError, match="one_master"), db.begin_nested():
        sample.insert(db, "branch", **row)
    sample.insert(db, "branch", **row, listener_id=listener)
    with pytest.raises(IntegrityError, match="one_per_listener"), db.begin_nested():
        sample.insert(db, "branch", **row, listener_id=listener)


@pytest.mark.parametrize("speakers", [0, 1, 4, 5])
@M24
def test_one_to_four_speakers(db: Connection, speakers: int) -> None:
    rows = sample.episode(db, published=True)
    voices = {f"host_{n}": f"voice_{n}" for n in range(speakers)}
    row: dict[str, Any] = {"episode_version_id": rows.version, "listener_id": uuid4()}
    if 1 <= speakers <= 4:
        sample.insert(db, "branch", **row, voices=voices)
    else:
        with pytest.raises(IntegrityError), db.begin_nested():
            sample.insert(db, "branch", **row, voices=voices)


@M24
def test_a_request_id_is_used_once_on_a_branch(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    request = uuid4()
    sample.question(db, rows.copy, rows.segment, request_id=request)
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.question(db, rows.copy, rows.segment, request_id=request)


@M24
def test_questions_stay_inside_their_branch(db: Connection) -> None:
    rows, other = sample.episode(db, published=True), sample.episode(db, published=True)
    question = sample.question(db, rows.copy, rows.segment)
    sample.question(db, rows.copy, rows.segment, parent_question_id=question)
    sample.item(db, rows.copy, rows.segment, order_key="z", question_id=question)
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.question(db, other.copy, other.segment, parent_question_id=question)
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.item(db, other.copy, other.segment, order_key="z", question_id=question)


@pytest.mark.parametrize("bad", [{"state": "lost"}, {"input": "fax"}, {"anchor_word": -1}])
@M24
def test_bad_questions(db: Connection, bad: dict[str, Any]) -> None:
    rows = sample.episode(db, published=True)
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.question(db, rows.copy, rows.segment, **bad)


@pytest.mark.parametrize("bad", [{"sentences": []}, {"sentences": {"id": "s1"}}, {"origin": "ad"}])
@M24
def test_bad_segments(db: Connection, bad: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.segment(db, **bad)


@M24
def test_one_event_for_each_branch_version(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    row: dict[str, Any] = {"branch_id": rows.copy, "branch_version": 2, "payload": {}}
    sample.insert(db, "branch_event", **row, kind="insert")
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.insert(db, "branch_event", **row, kind="remove")


def render(db: Connection, segment: Any, **values: Any) -> Any:
    row = {"voice": "warm", "provider": "fake", "model_version": "1", "cache_key": "k"}
    text_row = {"script_text": "Hello.", "spoken_text": "Hello.", "state": "queued"}
    return sample.insert(
        db, "audio_render", segment_version_id=segment, **(row | text_row | values)
    )


@M25
def test_finished_audio_has_a_file_and_never_changes(db: Connection) -> None:
    line = sample.segment(db)
    done = {"file_ref": "a", "timings_ref": "t", "duration_ms": 900, "checksum": "c"}
    for missing in done:
        with pytest.raises(IntegrityError, match="finished_has_a_file"), db.begin_nested():
            render(db, line, state="finished", **(done | {missing: None}))
    audio = render(db, line)
    db.execute(
        text(
            "update audio_render set state = 'finished', file_ref = 'a', timings_ref = 't',"
            " duration_ms = 900, checksum = 'c' where id = :i"
        ),
        {"i": audio},
    )
    changes = [
        f"update audio_render set {column}"
        for column in (
            "file_ref = 'b'",
            "timings_ref = 'b'",
            "duration_ms = 1",
            "checksum = 'b'",
            "state = 'failed'",
            "voice = 'b'",
            "script_text = 'b'",
            "spoken_text = 'b'",
            "cache_key = 'b'",
        )
    ]
    for change in [*changes, "delete from audio_render"]:
        with pytest.raises(IntegrityError, match="cannot be changed"), db.begin_nested():
            db.execute(text(f"{change} where id = :i"), {"i": audio})
    with pytest.raises(IntegrityError, match="one_render"), db.begin_nested():
        render(db, line)


@M25
def test_progress_is_kept_for_each_device(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    place = {"branch_id": rows.copy, "segment_version_id": rows.segment, "sentence_id": "s1"}
    phone = uuid4()
    sample.insert(db, "listening_progress", **place, device_id=phone, word=0, percent=1)
    sample.insert(db, "listening_progress", **place, device_id=uuid4(), word=0, percent=100)
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.insert(db, "listening_progress", **place, device_id=phone, word=0, percent=1)
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.insert(db, "listening_progress", **place, device_id=uuid4(), word=0, percent=101)


@M24
def test_item_rules_also_hold_for_changes(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    for change in ("end_sentence = 4", "chapter = 9"):
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(
                text(f"update playlist_item set {change} where id = :i"), {"i": rows.copy_item}
            )


@M24
def test_a_chapter_of_another_episode_is_refused(db: Connection) -> None:
    rows, other = sample.episode(db, published=True), sample.episode(db, published=False)
    sample.insert(db, "chapter", episode_version_id=other.version, number=2, title="Two")
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.item(db, rows.copy, rows.segment, order_key="z", chapter=2)
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.item(
            db, rows.copy, rows.segment, order_key="z", chapter=2, episode_version_id=other.version
        )


@M24
def test_a_chapter_in_use_cannot_be_removed(db: Connection) -> None:
    rows = sample.episode(db, published=False)
    for change in ("delete from chapter", "update chapter set number = 2"):
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(text(f"{change} where episode_version_id = :i"), {"i": rows.version})


@M24
def test_one_update_can_rewrite_every_order_key(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    for key in ("n", "o"):
        sample.item(db, rows.copy, rows.segment, order_key=key)
    db.execute(
        text("update playlist_item set order_key = chr(ascii(order_key) + 1) where branch_id = :b"),
        {"b": rows.copy},
    )


@pytest.mark.parametrize("bad", [{"kind": "other"}, {"branch_version": 1}])
@M24
def test_bad_events(db: Connection, bad: dict[str, Any]) -> None:
    rows = sample.episode(db, published=True)
    row: dict[str, Any] = {"branch_id": rows.copy, "branch_version": 2, "payload": {}}
    row["kind"] = "insert"
    with pytest.raises(IntegrityError), db.begin_nested():
        sample.insert(db, "branch_event", **(row | bad))


@M24
def test_a_master_has_no_questions_events_or_progress(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    place = {"segment_version_id": rows.segment, "sentence_id": "s1", "word": 0, "percent": 1}
    with pytest.raises(IntegrityError, match="no listener"), db.begin_nested():
        sample.question(db, rows.master, rows.segment)
    with pytest.raises(IntegrityError, match="no listener"), db.begin_nested():
        sample.insert(
            db, "branch_event", branch_id=rows.master, branch_version=2, kind="insert", payload={}
        )
    with pytest.raises(IntegrityError, match="no listener"), db.begin_nested():
        sample.insert(db, "listening_progress", branch_id=rows.master, device_id=uuid4(), **place)


@M24
def test_the_application_can_do_its_work(db: Connection) -> None:
    """ES-02 section 7: insert, answer and remove, with the application's own rights."""
    rows = sample.episode(db, published=True)
    asked = sample.question(db, rows.copy, rows.segment)
    db.execute(text("update question set state = 'inserted' where id = :i"), {"i": asked})
    added = sample.item(db, rows.copy, rows.segment, order_key="z", question_id=asked)
    sample.insert(
        db, "branch_event", branch_id=rows.copy, branch_version=2, kind="insert", payload={}
    )
    db.execute(text("delete from playlist_item where id = :i"), {"i": added})
    db.execute(text("delete from branch_event where branch_id = :i"), {"i": rows.copy})
