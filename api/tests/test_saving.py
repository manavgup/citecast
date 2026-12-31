"""M3.8: a change is saved whole or not at all, and ES-02 section 5 holds after every change."""

import random
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from api.playback import answers, branches, questions
from api.playback.answers import save_segments
from api.playback.model import Playlist, Position, Question
from api.playback.operations import Answer
from api.playback.positions import word_at
from api.speech.renders import without_audio
from api.storage import store
from api.tests import playlists, sample
from api.tests.listening import Player, drain
from api.tests.stop_at import STEPS
from api.tests.test_listening import ANSWER, STANDARD

SEQUENCES, STEPS_EACH = 100, 6


def check_section_5(connection: Connection, branch: UUID) -> Playlist:
    """The five rules, read from the database."""
    playlist = branches.read_playlist(connection, branch)
    items = playlist.items
    master = connection.execute(
        text("""
            select m.id from branch b join branch m on m.episode_version_id = b.episode_version_id
            where b.id = :b and m.listener_id is null
        """),
        {"b": branch},
    ).scalar_one()
    original = branches.read_playlist(connection, master).items
    # 1. Script intact
    script = [(i.segment.id, n) for i in items if not i.question_id for n in range(i.first, i.end)]
    assert script == [(i.segment.id, n) for i in original for n in range(i.first, i.end)]
    # 2. Audio present
    assert without_audio(connection, [i.segment.id for i in items]) == set()
    # 3. Threads together, with the bridge last
    run = 0
    for item in items:
        assert item.question_id or run == 0, "A thread was cut by the script"
        run = 0 if item.segment.origin in ("script", "bridge") else run + 1
    assert run == 0
    # 4. Versions count up, with one event for each
    version = connection.execute(
        text("select version from branch where id = :b"), {"b": branch}
    ).scalar_one()
    query = "select branch_version from branch_event where branch_id = :b order by 1"
    events = list(connection.execute(text(query), {"b": branch}).scalars())
    assert events == list(range(2, version + 1))
    # 5. No empty items
    assert all(item.first < item.end for item in items)
    # A question is in the playlist exactly when its state says so.
    assert {i.question_id for i in items} - {None} == {q.id for q in playlist.questions}
    return playlist


@pytest.mark.proves("T-BRN-03", "M3.8")
@pytest.mark.parametrize("step", STEPS)
def test_stopping_at_any_step_leaves_nothing_half_done(
    player: Player, studio: Engine, step: str
) -> None:
    with studio.begin() as owner:
        # So that this answer's audio has to be made again.
        owner.execute(text("truncate audio_render"))
        for item in branches.read_playlist(owner, UUID(player.branch)).items:
            sample.insert(owner, "audio_render", **finished(item.segment.id))
    before = player.content()
    question = player.ask(STANDARD, player.place(1)).json()["question_id"]
    command = [sys.executable, "-m", "api.tests.stop_at"]
    assert subprocess.run([*command, step], check=False).returncode == 9
    with studio.connect() as connection:
        check_section_5(connection, UUID(player.branch))
    committed = step == "after the commit"
    if not committed:
        assert player.load().content() == before
    time.sleep(0.6)
    assert subprocess.run([*command, "never"], check=False).returncode == 0
    with studio.connect() as connection:
        check_section_5(connection, UUID(player.branch))
    assert player.load().spoken().count(ANSWER[0]) == 1
    assert player.question(question)["state"] == "inserted"
    assert player.playlist["version"] == 2


def finished(segment: UUID) -> dict[str, Any]:
    file = store().put(b'{"sentences": []}', "json")
    return {
        "segment_version_id": segment,
        "voice": "warm",
        "provider": "test",
        "model_version": "1",
        "cache_key": str(uuid4()),
        "script_text": "",
        "spoken_text": "",
        "file_ref": file.replace("json", "m4a"),
        "timings_ref": file,
        "duration_ms": 1,
        "checksum": "c",
        "state": "finished",
    }


@pytest.mark.proves("M3.8")
def test_an_answer_without_audio_is_never_inserted(player: Player, studio: Engine) -> None:
    question = UUID(player.ask(STANDARD, player.place(1)).json()["question_id"])
    silent = playlists.answer()
    with studio.begin() as connection:
        assert questions.move(connection, question, "preparing")
        save_segments(connection, list(silent.segments))
        with pytest.raises(questions.AudioMissingError):
            questions.insert_answer(connection, question, silent)
    assert player.load().playlist["version"] == 1


@pytest.mark.proves("M3.8")
def test_two_answers_that_finish_together_both_go_in(player: Player, studio: Engine) -> None:
    for item in (1, 3):
        assert player.ask(STANDARD, player.place(item)).status_code == 202
    command = [sys.executable, "-m", "api.tests.stop_at", "never"]
    workers = [subprocess.Popen(command) for _ in range(2)]
    assert [worker.wait(timeout=30) for worker in workers] == [0, 0]
    drain(studio, "live")
    with studio.connect() as connection:
        assert len(check_section_5(connection, UUID(player.branch)).questions) == 2
    assert player.load().playlist["version"] == 3


def waits(work: Callable[[], Any], first: Connection) -> Any:
    """Runs the work beside an open transaction. It must wait until that one is saved."""
    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(work)
        with pytest.raises(TimeoutError):
            running.result(timeout=0.5)
        first.commit()
        return running.result(timeout=10)


@pytest.mark.proves("M3.8")
def test_two_answers_in_one_sentence_wait_for_each_other(player: Player, studio: Engine) -> None:
    asked = [UUID(player.ask(STANDARD, player.place(1)).json()["question_id"]) for _ in range(2)]
    one, two = (answers.answer({"question_id": str(question)}) for question in asked)

    def second() -> None:
        with studio.begin() as connection:
            two(connection)

    with studio.connect() as first:
        one(first)
        waits(second, first)
    with studio.connect() as connection:
        playlist = check_section_5(connection, UUID(player.branch))
    order = [item.question_id for item in playlist.items if item.question_id]
    assert order == [asked[0]] * 4 + [asked[1]] * 4


@pytest.mark.proves("M3.8")
def test_a_removal_waits_for_the_one_before_and_is_then_refused(
    player: Player, studio: Engine
) -> None:
    ids = [player.ask_and_wait(STANDARD, player.place(1))["question_id"] for _ in range(2)]
    with studio.connect() as first:
        query = "select id from listener where name = 'ana'"
        owner = first.execute(text(query)).scalar_one()
        questions.remove(first, UUID(ids[0]), owner, 3, include_followups=False)
        refused = waits(lambda: player.remove(ids[1]), first)
    assert refused.json()["detail"] == {"code": "stale_branch", "version": 4}
    with studio.connect() as connection:
        assert len(check_section_5(connection, UUID(player.branch)).questions) == 1


@pytest.mark.proves("M3.12")
def test_saving_a_place_waits_for_a_removal(player: Player, studio: Engine) -> None:
    question = player.ask_and_wait(STANDARD, player.place(1))["question_id"]
    inside = next(n for n, i in enumerate(player.items) if i["origin"] == "answer")
    body = {"position": player.place(inside), "percent": 1, "device_id": str(uuid4())}
    address = f"/branches/{player.branch}/progress"
    with studio.connect() as first:
        query = "select id from listener where name = 'ana'"
        owner = first.execute(text(query)).scalar_one()
        questions.remove(first, UUID(question), owner, 2, include_followups=False)
        refused = waits(lambda: player.http.put(address, json=body), first)
    assert refused.json()["detail"]["code"] == "anchor_not_found"


@pytest.mark.proves("M3.8", "M3.9")
def test_removing_a_question_cancels_a_follow_up_that_is_waiting(
    player: Player, studio: Engine
) -> None:
    first = player.ask_and_wait(STANDARD, player.place(1))["question_id"]
    inside = next(n for n, i in enumerate(player.items) if i["origin"] == "answer")
    waiting = player.ask(STANDARD, player.place(inside)).json()["question_id"]
    assert player.remove(first).status_code == 200
    drain(studio, "live")
    assert player.question(waiting)["state"] == "cancelled"
    with studio.connect() as connection:
        assert check_section_5(connection, UUID(player.branch)).questions == ()


def spoken_answer(connection: Connection, followup: bool) -> Answer:
    said = playlists.answer(followup=followup)
    save_segments(connection, list(said.segments))
    for segment in said.segments:
        sample.insert(connection, "audio_render", **finished(segment.id))
    return said


def random_changes(db: Connection, seed: int, speakers: int) -> None:
    pick = random.Random(seed)  # noqa: S311
    names = [f"host_{n}" for n in range(speakers)]
    voices = {name: f"voice_{n}" for n, name in enumerate(names)}
    version = sample.insert(db, "episode_version", episode_id=uuid4(), number=1, title="T")
    for number in (1, 2):
        sample.insert(db, "chapter", episode_version_id=version, number=number, title="C")
    master = sample.insert(db, "branch", episode_version_id=version, voices=voices)
    counts = [[pick.randint(1, 4) for _ in range(max(2, speakers))] for _ in range(2)]
    script = playlists.script(*counts, speakers=speakers)
    save_segments(db, [item.segment for item in script.items])
    for item in script.items:
        sample.insert(db, "audio_render", **finished(item.segment.id))
        sample.item(
            db,
            master,
            item.segment.id,
            order_key=item.order_key,
            chapter=item.chapter,
            end_sentence=item.end,
        )
    db.execute(
        text("update episode_version set published_at = now() where id = :v"), {"v": version}
    )
    listener = uuid4()
    branch = branches.open_branch(db, version, listener)
    words = list(script.words())
    saved: dict[Position, str] = dict(pick.sample(words, min(5, len(words))))
    minutes = pick.sample(range(1000), STEPS_EACH)
    seen = 1
    for minute in minutes:
        playlist = branches.read_playlist(db, branch)
        action = pick.random()
        if action < 0.55 or not playlist.questions:
            parent = (
                pick.choice(playlist.questions)
                if playlist.questions and pick.random() < 0.4
                else None
            )
            anchor = pick.choice(words)[0]
            question, _ = questions.ask(
                db,
                branch,
                listener,
                seen,
                uuid4(),
                pick.choice(["text", "voice"]),
                "Q",
                anchor,
                parent.id if parent else None,
            )
            # Answers finish in any order, so give each its own time of asking.
            db.execute(
                text("update question set created_at = :t where id = :q"),
                {"t": playlists.START + timedelta(minutes=minute), "q": question},
            )
            assert questions.move(db, question, "preparing")
            said = spoken_answer(db, parent is not None)
            assert questions.insert_answer(db, question, said)
            saved[Position(said.answer[0].id, "s1", 1)] = said.answer[0].sentences[0].words[1]
        elif action < 0.85:
            gone: Question = pick.choice(playlist.questions)
            questions.remove(db, gone.id, listener, seen, include_followups=True)
        else:
            mixed = list(voices.values())
            pick.shuffle(mixed)
            voices = dict(zip(voices, mixed, strict=True))
            branches.change_voices(db, branch, listener, seen, voices)
            assert branches.read_playlist(db, branch) == playlist
            query = "select voices from branch where id = :b"
            assert db.execute(text(query), {"b": branch}).scalar_one() == voices
        seen += 1
        after = check_section_5(db, branch)
        assert branches.own_branch(db, branch, listener).version == seen
        here = {(i.segment.id, s.id) for i in after.items for s in i.sentences}
        for position, word in saved.items():
            there = (position.segment_version_id, position.sentence_id) in here
            assert word_at(after, position) == (word if there else None)


@pytest.mark.proves("T-BRN-02", "M3.8")
@pytest.mark.parametrize("batch", range(10))
def test_a_thousand_random_sequences_in_the_database(
    studio: Engine, db: Connection, batch: int
) -> None:
    for seed in range(batch * SEQUENCES, (batch + 1) * SEQUENCES):
        random_changes(db, seed, speakers=2)
        db.rollback()
        db.execute(text("set role citecast_app"))


@pytest.mark.proves("T-BRN-13", "M3.8")
@pytest.mark.parametrize("batch", range(10))
def test_a_thousand_random_sequences_with_four_speakers(
    studio: Engine, db: Connection, batch: int
) -> None:
    for seed in range(10_000 + batch * SEQUENCES, 10_000 + (batch + 1) * SEQUENCES):
        random_changes(db, seed, speakers=4)
        db.rollback()
        db.execute(text("set role citecast_app"))
