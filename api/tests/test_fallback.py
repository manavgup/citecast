"""What happens when the engine stops partway (ES-03 section 9): retries, fallback, or a person."""

import sys
import time
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from api.episodes import sample
from api.models import settings as models
from api.playback.playlist import read_items
from api.speech import settings
from api.speech.audio_jobs import queue_episode
from api.speech.catalogue import queue_catalogue
from api.speech.contract import (
    BadOutputError,
    RejectedError,
    SpeechRequest,
    SpeechResult,
    UnavailableError,
)
from api.speech.fake import FakeProvider
from api.speech.openai_compatible import OpenAICompatibleProvider
from api.speech.renders import render
from api.storage import store
from api.tests import speech_server
from api.tests.api_client import client
from api.tests.listening import Player, drain
from api.tests.making import Maker, manual
from workers.queue import take_job

SERVER, TONES = "openai_compatible", "fake"
STANDARD = "What counts as a standard change?"


class Studio:
    """An episode in production, with the engines that a test chooses."""

    def __init__(self, engine: Engine, patch: pytest.MonkeyPatch) -> None:
        self.engine, self.patch = engine, patch
        self.version = UUID(int=0)
        self.delays: list[int] = []

    def use(self, provider: str, fallback: str | None = None) -> None:
        self.patch.setenv("SPEECH_PROVIDER", provider)
        self.patch.setenv("SPEECH_FALLBACK", fallback or "")
        settings.settings.cache_clear()
        settings.provider.cache_clear()

    def queue(self) -> None:
        with self.engine.begin() as connection:
            self.version = sample.load(connection, sample.read(), publish=False)
            queue_episode(connection, self.version)

    def work(self) -> None:
        """Until nothing is left, without really waiting between two tries."""
        while drain(self.engine, "background"):
            waiting = "select extract(epoch from run_after - now()) from job where state = 'queued'"
            self.delays += [round(delay) for (delay,) in self.rows(waiting)]
            with self.engine.begin() as connection:
                now = "update job set run_after = now() where state = 'queued'"
                connection.execute(text(now))

    def rows(self, query: str, **values: Any) -> list[Any]:
        with self.engine.connect() as connection:
            return list(connection.execute(text(query), values).all())

    def progress(self) -> dict[str, Any]:
        answer = client("ana").get(f"/episode-versions/{self.version}/audio")
        assert answer.status_code == 200
        return answer.json()

    def states(self) -> list[str]:
        return [chapter["state"] for chapter in self.progress()["chapters"]]

    def files(self) -> dict[int, tuple[str, str]]:
        query = "select chapter, provider, file_ref from chapter_audio"
        return {row.chapter: (row.provider, row.file_ref) for row in self.rows(query)}


@pytest.fixture
def making(studio: Engine, monkeypatch: pytest.MonkeyPatch) -> Studio:
    return Studio(studio, monkeypatch)


@pytest.fixture
def server(making: Studio) -> Iterator[speech_server.SpeechServer]:
    with speech_server.running(TONES) as running:
        making.patch.setenv("SPEECH_ADDRESS", running.address)
        making.patch.setenv("SPEECH_MODEL", "test-1")
        yield running


def lines_in_first_chapter() -> int:
    return len(sample.read().chapters[0].segments)


@pytest.mark.proves("T-SPK-09", "M4.10")
def test_an_engine_that_stops_midway_is_replaced_for_whole_chapters(
    making: Studio, server: speech_server.SpeechServer
) -> None:
    server.lines = lines_in_first_chapter() + 2
    making.use(SERVER, TONES)
    making.queue()
    making.work()
    # 5 seconds, then 20, for each of the two chapters and for the prepared answers.
    assert sorted(set(making.delays)) == [5, 20]
    assert {n: provider for n, (provider, _) in making.files().items()} == {
        1: SERVER,
        2: TONES,
        3: TONES,
    }
    states = making.progress()
    assert states["published"] and making.states() == ["ready"] * 3

    player = Player(client("ana"), making.engine, making.version).open()
    engine_of = {
        str(row.id): row.provider for row in making.rows("select id, provider from audio_render")
    }
    # Two lines of chapter 2 have sound from both engines. Only the chapter's own engine is used.
    both = "select segment_version_id from audio_render group by 1 having count(*) > 1"
    assert len(making.rows(both)) >= 2
    for chapter in player.playlist["chapters"]:
        assert player.http.get(chapter["audio"]["url"]).status_code == 200
        used = {
            engine_of[item["render"]["id"]]
            for item in player.items
            if item["chapter"] == chapter["number"]
        }
        assert used == {making.files()[chapter["number"]][0]}
        starts = sorted(chapter["audio"]["starts"].values())
        mine = [i["render"] for i in player.items if i["chapter"] == chapter["number"]]
        for begin, end, one in zip(starts, starts[1:], mine, strict=False):
            assert begin + one["duration_ms"] <= end, "The times belong to this file"
    listed = client("ana").get("/episodes").json()["episodes"][0]
    total = "select sum(duration_ms) from chapter_audio"
    assert listed["duration_ms"] == making.rows(total)[0][0]


@pytest.mark.proves("M4.10")
def test_the_times_always_come_from_the_engine_of_the_chapters_file(
    making: Studio, server: speech_server.SpeechServer
) -> None:
    server.lines = 0
    making.use(SERVER, TONES)
    making.queue()
    making.work()
    player = Player(client("ana"), making.engine, making.version).open()
    before = [item["render"]["id"] for item in player.items]
    # Later, every line also gets sound from the usual engine, but no chapter does.
    server.lines = None
    with making.engine.connect() as connection:
        lines = read_items(connection, UUID(player.branch))
    for line in lines:
        voice = player.playlist["voices"][line.segment.speaker_id]
        render(making.engine, store(), line.segment, voice)
    assert [item["render"]["id"] for item in player.load().items] == before


@pytest.mark.proves("T-SPK-09", "M4.10")
def test_with_no_fallback_it_stops_and_a_person_can_start_it_again(
    making: Studio, server: speech_server.SpeechServer
) -> None:
    server.lines = lines_in_first_chapter() + 2
    making.use(SERVER)
    making.queue()
    making.work()
    kept = making.files()
    assert set(kept) == {1}
    assert making.progress() == {
        "published": False,
        "chapters": [
            {"number": 1, "state": "ready", "reason": None},
            {"number": 2, "state": "needs_you", "reason": "engine_unavailable"},
            {"number": 3, "state": "needs_you", "reason": "engine_unavailable"},
        ],
        "answers": {"state": "needs_you", "reason": "engine_unavailable"},
    }
    # The two lines that were made in chapter 2 are kept, so only the rest is asked for.
    server.lines = None
    said = {asked["input"] for asked in server.asked[: lines_in_first_chapter() + 2]}
    server.asked.clear()
    making.queue()
    assert making.states() == ["ready", "making", "making"]
    making.work()
    assert making.progress()["published"] and making.files()[1] == kept[1]
    assert not said & {asked["input"] for asked in server.asked}


@pytest.mark.proves("M4.10")
def test_a_line_the_engine_refuses_is_not_tried_again_and_does_not_change_engine(
    making: Studio, server: speech_server.SpeechServer
) -> None:
    server.answer = (422, b"")
    making.use(SERVER, TONES)
    making.queue()
    making.work()
    assert making.delays == [] and making.files() == {}
    # The first line of each of three chapters, and of the answers.
    assert len(server.asked) == 4
    reasons = {chapter["reason"] for chapter in making.progress()["chapters"]}
    assert reasons == {"line_refused"}


@pytest.mark.proves("M4.10")
def test_bad_output_is_tried_once_more_and_then_the_fallback_is_used(
    making: Studio, server: speech_server.SpeechServer
) -> None:
    server.answer = (200, b"not a sound")
    making.use(SERVER, TONES)
    making.queue()
    making.work()
    assert making.delays == []
    assert len(server.asked) == 8
    assert making.progress()["published"]
    assert {provider for provider, _ in making.files().values()} == {TONES}


@pytest.mark.proves("M4.10")
def test_bad_output_that_happens_once_is_not_noticed(
    making: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    real = FakeProvider.synthesize

    def once(self: FakeProvider, request: SpeechRequest) -> SpeechResult:
        calls.append(request.spoken_text)
        if len(calls) == 1:
            raise BadOutputError("Cut off")
        return real(self, request)

    monkeypatch.setattr(FakeProvider, "synthesize", once)
    making.use(TONES)
    making.queue()
    making.work()
    assert making.progress()["published"] and calls[0] == calls[1]
    assert making.delays == []


@pytest.mark.proves("M4.10")
def test_a_worker_that_keeps_stopping_leaves_the_chapter_to_a_person(making: Studio) -> None:
    making.use(TONES)
    making.queue()
    with making.engine.begin() as connection:
        connection.execute(text("delete from job where payload ->> 'chapter' is distinct from '2'"))
    for _ in range(3):
        assert take_job(making.engine, "background", ["chapter_audio"], 0.001)
        time.sleep(0.01)
    assert take_job(making.engine, "background", ["chapter_audio"], 60) is None
    assert making.progress()["chapters"][1] == {
        "number": 2,
        "state": "needs_you",
        "reason": "worker_failed",
    }


@pytest.mark.proves("M4.10")
def test_only_a_signed_in_person_can_read_it_and_an_unknown_episode_is_not_found(
    making: Studio,
) -> None:
    address = f"/episode-versions/{UUID(int=1)}/audio"
    assert client("ana").get(address).status_code == 404
    assert client().get(address).status_code == 401


@pytest.fixture
def outside() -> Iterator[list[Any]]:
    """Every address that Python opens or looks up, apart from this machine's own."""
    seen: list[Any] = []
    watching = [True]

    def hook(event: str, arguments: tuple[Any, ...]) -> None:
        if watching and event in ("socket.connect", "socket.getaddrinfo"):
            place = arguments[1] if event == "socket.connect" else arguments
            if not (isinstance(place, tuple) and place[0] in ("127.0.0.1", "localhost", "::1")):
                seen.append(place)

    sys.addaudithook(hook)
    yield seen
    watching.clear()


@pytest.mark.proves("T-SPK-04", "M4.10")
@pytest.mark.parametrize("fallback", [None, SERVER])
def test_a_key_in_the_environment_never_sends_anything_outside(
    making: Studio, outside: list[Any], fallback: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("OPENAI_API_KEY", "ELEVENLABS_API_KEY", "AZURE_SPEECH_KEY"):
        making.patch.setenv(name, "a-paid-key")
    making.patch.setenv("SPEECH_MODEL", "tts-1")
    if fallback:
        # The paid service is even named as the fallback, and our own engine is down.
        making.patch.setenv("SPEECH_ADDRESS", "https://api.openai.com")

        def down(*_: Any) -> SpeechResult:
            raise UnavailableError("Down")

        monkeypatch.setattr(FakeProvider, "synthesize", down)
        making.use(TONES, fallback)
    else:
        with speech_server.running(TONES) as stopped:
            making.patch.setenv("SPEECH_ADDRESS", stopped.address)
        making.use(SERVER)
    making.queue()
    making.work()
    reason = "engine_not_allowed" if fallback else "engine_unavailable"
    assert {chapter["reason"] for chapter in making.progress()["chapters"]} == {reason}
    assert making.files() == {}
    assert outside == []


@pytest.mark.proves("M4.10")
@pytest.mark.parametrize(
    ("answer", "tries"), [((503, b""), 2), ((422, b""), 1), ((200, b"not a sound"), 2)]
)
def test_a_live_answer_that_cannot_be_spoken_is_text_only(
    making: Studio, server: speech_server.SpeechServer, answer: tuple[int, bytes], tries: int
) -> None:
    making.use(TONES)
    making.queue()
    making.work()
    player = Player(client("ana"), making.engine, making.version).open()
    before = player.content()
    making.use(SERVER, TONES)
    server.answer = answer
    asked = player.ask_and_wait(STANDARD, player.place(1))
    assert asked["state"] == "text_only"
    assert asked["result"]["text"].startswith("One that is on the pre-approved list.")
    assert len(server.asked) == tries
    assert player.content() == before


@pytest.mark.proves("M4.10")
def test_a_change_of_voice_uses_one_engine_for_a_whole_chapter(
    making: Studio, server: speech_server.SpeechServer
) -> None:
    making.use(SERVER, TONES)
    making.queue()
    with making.engine.begin() as connection:
        queue_catalogue(connection)
    making.work()
    player = Player(client("ana"), making.engine, making.version).open()
    server.lines = 2
    voices = {"host_a": "calm", "host_b": "clear"}
    body = {"branch_version": 1, "voices": voices}
    assert player.http.put(f"/branches/{player.branch}/voices", json=body).status_code == 200
    making.work()
    engine_of = {
        str(row.id): row.provider for row in making.rows("select id, provider from audio_render")
    }
    items = player.load().items
    assert {(i["speaker_id"], i["render"]["voice"]) for i in items} == set(voices.items())
    assert {engine_of[item["render"]["id"]] for item in items} == {TONES}


def test_a_fallback_must_be_another_engine_with_the_same_voices() -> None:
    found = settings.raw()
    assert settings.read(found, TONES, SERVER).fallback == SERVER
    assert settings.read(found, TONES).fallback is None
    with pytest.raises(ValueError):
        settings.read(found, TONES, TONES)
    with pytest.raises(ValueError):
        settings.read(found, TONES, "unknown")
    voices = {name: dict(row) for name, row in found["voices"].items()}
    del voices["warm"][SERVER]
    with pytest.raises(ValueError, match="warm"):
        settings.read(found | {"voices": voices}, TONES, SERVER)
    with pytest.raises(RejectedError):
        OpenAICompatibleProvider(()).synthesize(SpeechRequest("Hello.", "am_michael"))


@pytest.mark.proves("M4.10")
def test_a_podcast_from_documents_uses_the_fallback_for_chapters_and_edits(
    making: Studio, server: speech_server.SpeechServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MODEL_PROVIDER", "fake")
    models.model.cache_clear()
    making.use(SERVER, TONES)
    server.lines = 0  # The first engine never answers.
    maker = Maker(client("ana"), making.engine)
    maker.add(manual(60))
    maker.start()
    making.work()
    maker.approve("outline")
    making.work()
    assert maker.making["status"] == "ready", maker.making["needs"]
    assert {row.provider for row in making.rows("select provider from chapter_audio")} == {TONES}
    line = next(one for one in maker.lines if not one["factual"] and not one["fixed"])
    words: dict[str, Any] = {"text": "Here is the next thing to look at.", "citations": []}
    maker.do(f"lines/{line['id']}", {"sentences": [words]}, method="PUT", status=202)
    making.work()
    assert maker.making["status"] == "ready", maker.making["needs"]
    assert "Here is the next thing to look at." in [maker.text(one) for one in maker.lines]
    models.model.cache_clear()
