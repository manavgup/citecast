"""Failure, retry and fallback (ES-03 sections 7 and 9)."""

import logging
import socket
from typing import Any, cast
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from api.episodes import sample
from api.speech import audio_jobs, renders, settings
from api.speech.contract import (
    Capabilities,
    SpeechRequest,
    SpeechResult,
    UnavailableError,
)
from api.speech.fake import FakeProvider
from api.tests import listening
from workers import queue

CHAPTER_ONE_LINES = 6
# Chapter 2 starts with host_b, then host_a, so two lines means both speakers have begun.
STOP_AFTER = CHAPTER_ONE_LINES + 2


class SpareProvider(FakeProvider):
    """A second local engine, so a fallback can be told apart from the first."""

    def capabilities(self) -> Capabilities:
        return Capabilities(
            "spare", "1", False, 100_000, tuple(FakeProvider().capabilities().voices)
        )


class PaidProvider(FakeProvider):
    """A commercial engine that records every call. The tests never let it speak."""

    calls = 0

    def capabilities(self) -> Capabilities:
        voices = FakeProvider().capabilities().voices
        return Capabilities("paid", "1", True, 100_000, voices)

    def synthesize(self, request: SpeechRequest) -> SpeechResult:
        PaidProvider.calls += 1
        return super().synthesize(request)


class StopsAfter:
    """The local engine, until it has said a fixed number of lines."""

    def __init__(self, inner: FakeProvider, after: int) -> None:
        self.inner = inner
        self.speak = inner.synthesize
        self.after = after
        self.said = 0

    def capabilities(self) -> Capabilities:
        return self.inner.capabilities()

    def synthesize(self, request: SpeechRequest) -> SpeechResult:
        if self.said >= self.after:
            raise UnavailableError("The local speech service stopped.")
        self.said += 1
        return self.speak(request)


ORIGINAL_RAW = settings.raw


def _voices_with(engine: str) -> dict[str, Any]:
    found = ORIGINAL_RAW()
    voices = {name: row | {engine: row["fake"]} for name, row in found["voices"].items()}
    return found | {"voices": voices}


def _offer(monkeypatch: pytest.MonkeyPatch, name: str, factory: Any) -> None:
    monkeypatch.setitem(settings.ADAPTERS, name, factory)
    monkeypatch.setattr(settings, "raw", lambda: _voices_with(name))
    settings.settings.cache_clear()
    settings.provider.cache_clear()
    settings.fallback_provider.cache_clear()


def _stop_local(after: int = STOP_AFTER) -> StopsAfter:
    """The cached local engine stops after a few lines. Fallback engines are left alone."""
    real = settings.provider()
    if not isinstance(real, FakeProvider):
        raise TypeError("These tests stop the fake engine.")
    stopped = StopsAfter(real, after)
    real.synthesize = stopped.synthesize  # type: ignore[method-assign]
    return stopped


def _episode(engine: Engine) -> UUID:
    with engine.begin() as connection:
        version = sample.load(connection, sample.read(), publish=False)
        audio_jobs.queue_episode(connection, version)
    return version


def _drain(engine: Engine) -> None:
    listening.drain(engine, "background")


def _chapters(engine: Engine, version: UUID) -> list[tuple[int, str]]:
    query = text(
        "select chapter, provider from chapter_audio"
        " where episode_version_id = :id order by chapter"
    )
    with engine.connect() as connection:
        return [(row.chapter, row.provider) for row in connection.execute(query, {"id": version})]


def _line_providers(engine: Engine, version: UUID, chapter: int) -> set[str]:
    query = text("""
        select distinct r.provider from playlist_item i
        join branch b on b.id = i.branch_id
        join audio_render r on r.segment_version_id = i.segment_version_id
        where b.episode_version_id = :id and b.listener_id is null
          and i.chapter = :chapter and r.state = 'finished'
    """)
    with engine.connect() as connection:
        rows = connection.execute(query, {"id": version, "chapter": chapter}).scalars()
        return set(rows)


def _lines_with(engine: Engine, version: UUID, chapter: int, provider: str) -> int:
    query = text("""
        select count(distinct i.segment_version_id) from playlist_item i
        join branch b on b.id = i.branch_id
        join audio_render r on r.segment_version_id = i.segment_version_id
        where b.episode_version_id = :id and b.listener_id is null
          and i.chapter = :chapter and r.state = 'finished' and r.provider = :provider
    """)
    with engine.connect() as connection:
        return int(
            connection.execute(
                query, {"id": version, "chapter": chapter, "provider": provider}
            ).scalar_one()
        )


def _line_count(engine: Engine, version: UUID, chapter: int) -> int:
    query = text("""
        select count(*) from playlist_item i
        join branch b on b.id = i.branch_id
        where b.episode_version_id = :id and b.listener_id is null and i.chapter = :chapter
    """)
    with engine.connect() as connection:
        return int(connection.execute(query, {"id": version, "chapter": chapter}).scalar_one())


def _speakers_in(engine: Engine, version: UUID, chapter: int, provider: str) -> set[str]:
    query = text("""
        select distinct s.speaker_id from playlist_item i
        join branch b on b.id = i.branch_id
        join segment_version s on s.id = i.segment_version_id
        join audio_render r on r.segment_version_id = i.segment_version_id
        where b.episode_version_id = :id and b.listener_id is null
          and i.chapter = :chapter and r.state = 'finished' and r.provider = :provider
    """)
    with engine.connect() as connection:
        rows = connection.execute(
            query, {"id": version, "chapter": chapter, "provider": provider}
        ).scalars()
        return set(rows)


def _published(engine: Engine, version: UUID) -> bool:
    query = text("select published_at is not null from episode_version where id = :id")
    with engine.connect() as connection:
        return bool(connection.execute(query, {"id": version}).scalar_one())


@pytest.fixture
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(queue, "RETRY_SECONDS", {"live": 0, "background": 0})
    if hasattr(renders, "RETRY_SECONDS"):
        monkeypatch.setattr(renders, "RETRY_SECONDS", {"live": 0, "bulk": 0})


@pytest.mark.proves("T-SPK-09", "M4.10")
def test_t_spk_09_fallback_re_renders_the_unfinished_chapter_for_every_speaker(
    studio: Engine, monkeypatch: pytest.MonkeyPatch, no_wait: None
) -> None:
    _offer(monkeypatch, "spare", SpareProvider)
    monkeypatch.setenv("SPEECH_FALLBACK", "spare")
    settings.settings.cache_clear()
    settings.provider.cache_clear()
    settings.fallback_provider.cache_clear()
    _stop_local()
    version = _episode(studio)
    _drain(studio)

    kept = _chapters(studio, version)
    assert kept[0] == (1, "fake"), "A finished chapter stays with the first engine"
    assert (2, "spare") in kept, "The unfinished chapter is made again with the fallback"
    assert _line_providers(studio, version, 1) == {"fake"}
    # Every line of the unfinished chapter, including ones the first engine had already said.
    assert _lines_with(studio, version, 2, "spare") == _line_count(studio, version, 2)
    assert _speakers_in(studio, version, 2, "spare") == {"host_a", "host_b"}
    later = {provider for chapter, provider in kept if chapter > 2}
    assert later <= {"spare"}
    assert _published(studio, version)


@pytest.mark.proves("T-SPK-09", "M4.10")
def test_t_spk_09_without_a_fallback_the_chapter_stops_and_says_so(
    studio: Engine,
    monkeypatch: pytest.MonkeyPatch,
    no_wait: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("SPEECH_FALLBACK", raising=False)
    settings.settings.cache_clear()
    settings.provider.cache_clear()
    settings.fallback_provider.cache_clear()
    _stop_local()
    version = _episode(studio)
    with caplog.at_level(logging.WARNING):
        _drain(studio)

    assert _chapters(studio, version) == [(1, "fake")]
    assert _line_providers(studio, version, 2) <= {"fake"}
    assert "spare" not in _line_providers(studio, version, 2)
    assert not _published(studio, version)
    assert "Needs you" in caplog.text


@pytest.mark.proves("T-SPK-04", "M4.10")
def test_t_spk_04_a_commercial_key_makes_no_outside_request(
    studio: Engine, monkeypatch: pytest.MonkeyPatch, no_wait: None
) -> None:
    PaidProvider.calls = 0
    _offer(monkeypatch, "paid", PaidProvider)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-test-not-a-real-key")
    monkeypatch.setenv("SPEECH_API_KEY", "speech-test-not-a-real-key")
    monkeypatch.setenv("SPEECH_FALLBACK", "paid")
    settings.settings.cache_clear()
    settings.provider.cache_clear()
    settings.fallback_provider.cache_clear()

    outside: list[str] = []
    original = socket.create_connection

    def watch(address: Any, *args: Any, **kwargs: Any) -> Any:
        first = cast(object, address[0] if isinstance(address, tuple) else address)
        host = str(first)
        if host not in {"127.0.0.1", "localhost", "::1"}:
            outside.append(host)
            raise OSError(f"blocked {host}")
        return original(cast(Any, address), *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", watch)
    _stop_local()
    version = _episode(studio)
    _drain(studio)

    assert PaidProvider.calls == 0
    assert outside == []
    assert settings.settings().allow_commercial is False
    assert not FakeProvider().capabilities().commercial
    assert _chapters(studio, version) == [(1, "fake")]
    assert not _published(studio, version)


@pytest.mark.proves("M4.10")
def test_an_unavailable_line_is_tried_again_before_the_chapter_fails(
    studio: Engine, monkeypatch: pytest.MonkeyPatch, no_wait: None
) -> None:
    tries = {"n": 0}
    real = FakeProvider()

    class Flaky:
        def capabilities(self) -> Capabilities:
            return real.capabilities()

        def synthesize(self, request: SpeechRequest) -> SpeechResult:
            tries["n"] += 1
            if tries["n"] == 1:
                raise UnavailableError("The local speech service stopped.")
            return real.synthesize(request)

    flaky = Flaky()
    real_engine = settings.provider()
    real_engine.capabilities = flaky.capabilities  # type: ignore[method-assign]
    real_engine.synthesize = flaky.synthesize  # type: ignore[method-assign]
    version = _episode(studio)
    _drain(studio)
    assert tries["n"] > 1
    assert _published(studio, version)
