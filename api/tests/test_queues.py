"""A listener who changes a voice does not wait behind whole episodes (ES-03 section 9)."""

import pytest
from sqlalchemy import Engine, text

from api.speech import audio_jobs
from api.speech.contract import UnavailableError
from api.tests.listening import Player


def made(engine: Engine, voice: str) -> int:
    query = "select count(*) from audio_render where voice = :voice"
    with engine.connect() as connection:
        return connection.execute(text(query), {"voice": voice}).scalar_one()


def test_the_next_lines_get_the_new_voice_on_the_live_queue(player: Player, studio: Engine) -> None:
    with studio.begin() as connection:
        query = "update branch set voices = cast(:v as jsonb) where id = :id"
        voices = '{"host_a": "calm", "host_b": "clear"}'
        connection.execute(text(query), {"v": voices, "id": player.branch})
        audio_jobs.queue_voices(connection, player.branch, 9)  # type: ignore[arg-type]
        found = connection.execute(text("select kind, pool from job where kind like 'voice%'"))
        assert set(map(tuple, found)) == {("voice_audio", "background"), ("voice_ahead", "live")}
    before = made(studio, "calm") + made(studio, "clear")
    audio_jobs.voice_ahead({"branch_id": str(player.branch)})
    after = made(studio, "calm") + made(studio, "clear")
    assert 0 < after - before <= audio_jobs.LINES_AHEAD


def test_an_engine_that_is_down_leaves_it_to_the_other_job(
    player: Player, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_: object, **__: object) -> None:
        raise UnavailableError("down")

    monkeypatch.setattr(audio_jobs, "render", down)
    audio_jobs.voice_ahead({"branch_id": str(player.branch)})
