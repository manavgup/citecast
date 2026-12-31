"""A listener who changes a voice does not wait behind whole episodes (ES-03 section 9)."""

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from api.speech import audio_jobs
from api.speech.contract import UnavailableError
from api.tests.listening import Player
from workers.queue import add_job, work_once


def made(engine: Engine) -> int:
    query = "select count(*) from audio_render where voice in ('calm', 'clear')"
    with engine.connect() as connection:
        return connection.execute(text(query)).scalar_one()


def test_the_next_lines_get_the_new_voice_one_job_at_a_time(
    player: Player, studio: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audio_jobs, "LINES_AHEAD", 3)
    branch = UUID(str(player.branch))
    with studio.begin() as connection:
        query = "update branch set voices = cast(:v as jsonb) where id = :id"
        voices = '{"host_a": "calm", "host_b": "clear"}'
        connection.execute(text(query), {"v": voices, "id": branch})
        audio_jobs.queue_voices(connection, branch, 9)
        found = connection.execute(text("select kind, pool from job where kind like 'voice%'"))
        assert set(map(tuple, found)) == {("voice_audio", "background"), ("voice_ahead", "live")}
        # A question that comes now is after one line, not after all of them.
        add_job(connection, "live", "question", {}, key="question")
    order: list[str] = []

    def ahead(payload: dict[str, Any]) -> audio_jobs.Commit:
        before = made(studio)
        commit = audio_jobs.voice_ahead(payload)
        order.append(f"{made(studio) - before} line")
        return commit

    def question(_: dict[str, Any]) -> audio_jobs.Commit:
        order.append("question")
        return lambda _: None

    while work_once(studio, "live", {"voice_ahead": ahead, "question": question}):
        pass
    assert order == ["1 line", "question", "1 line", "1 line", "0 line"]


def test_an_engine_that_is_down_leaves_it_to_the_other_job(
    player: Player, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_: object, **__: object) -> None:
        raise UnavailableError("down")

    monkeypatch.setattr(audio_jobs, "render", down)
    audio_jobs.voice_ahead({"branch_id": str(player.branch), "version": 1, "line": 0})
