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
    for change in ("update audio_render set file_ref = 'b'", "delete from audio_render"):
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
