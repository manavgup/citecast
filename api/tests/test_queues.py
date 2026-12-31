"""M4.9: live lines never wait behind bulk rendering (ES-03 section 9, SPK-010, T-SPK-08)."""

import threading
import time
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text

from api.playback.answers import save_segments
from api.playback.branches import change_voices, open_branch
from api.playback.model import Segment, Sentence
from api.speech import renders, settings
from api.speech.audio_jobs import queue_voices
from api.speech.contract import SpeechRequest, SpeechResult, UnavailableError
from api.speech.fake import GAP_MS, WORD_MS
from api.storage import store
from api.tests.listening import drain, publish

# A live line has 5 seconds (ES-03 section 9). Bulk has 60.
LIVE_DEADLINE_S = 5.0
# A bulk line holds the engine longer than the live deadline. A live line on its own is quick.
BULK_SECONDS = 6.0
LIVE_SECONDS = 0.2
# 45 minutes of fake speech: each word is WORD_MS + GAP_MS.
MINUTE_MS = 60 * 1000
WORDS_FOR_45_MIN = (45 * MINUTE_MS) // (WORD_MS + GAP_MS)


def line(*words: str, speaker: str = "host_a") -> Segment:
    sentence = Sentence("s1", words)
    return Segment(uuid4(), speaker, "script", (sentence,))


def tag(number: int) -> str:
    """A unique word the normalizer will say, with no digits."""
    letters: list[str] = []
    number += 1
    while number:
        number, rest = divmod(number - 1, 26)
        letters.append(chr(ord("a") + rest))
    return "x" + "".join(reversed(letters))


def episode_of_45_minutes() -> list[Segment]:
    """Unique lines whose fake speech lasts 45 minutes, so each one is rendered."""
    count = max(1, WORDS_FOR_45_MIN // 40)
    return [line(*(["word"] * 39), tag(n)) for n in range(count)]


def live_lines() -> list[Segment]:
    return [line("We", "have", "a", "question", "number", f"{n}.") for n in range(20)]


class SlowEngine:
    def __init__(self, real: object, delay: float) -> None:
        self._real = real
        self._delay = delay
        self._busy = threading.Lock()

    def capabilities(self) -> object:
        return self._real.capabilities()  # type: ignore[no-any-return]

    def synthesize(self, request: SpeechRequest) -> SpeechResult:
        with self._busy:
            time.sleep(self._delay)
            return self._real.synthesize(request)  # type: ignore[no-any-return]


@pytest.fixture
def slow_engine(studio: Engine, monkeypatch: pytest.MonkeyPatch) -> Engine:
    """Live and bulk each have their own engine. Bulk lines take longer than the live deadline."""
    real = settings.provider()
    engines = {"live": SlowEngine(real, LIVE_SECONDS), "background": SlowEngine(real, BULK_SECONDS)}

    def chosen(pool: str = "background") -> SlowEngine:
        return engines[pool]

    monkeypatch.setattr(renders, "provider", chosen)
    return studio


def save(engine: Engine, lines: list[Segment]) -> None:
    with engine.begin() as connection:
        save_segments(connection, lines)


@pytest.mark.proves("T-SPK-08", "M4.9")
def test_twenty_live_lines_meet_the_deadline_while_a_long_episode_renders(
    slow_engine: Engine,
) -> None:
    bulk = episode_of_45_minutes()
    live = live_lines()
    save(slow_engine, [*bulk, *live])
    voices = {"host_a": "warm"}
    started = threading.Event()
    finished_bulk = threading.Event()
    stop_bulk = threading.Event()

    def render_episode() -> None:
        started.set()
        for one in bulk:
            if stop_bulk.is_set():
                return
            renders.render(slow_engine, store(), one, voices[one.speaker_id], pool="background")
        finished_bulk.set()

    worker = threading.Thread(target=render_episode)
    worker.start()
    try:
        assert started.wait(2)
        # Let bulk take its engine first, as when an episode is already being made.
        time.sleep(LIVE_SECONDS)
        times: list[float] = []
        for one in live:
            begin = time.monotonic()
            renders.render(slow_engine, store(), one, voices[one.speaker_id], pool="live")
            times.append(time.monotonic() - begin)
        overlapped = not finished_bulk.is_set()
    finally:
        stop_bulk.set()
        worker.join(timeout=15)
    missed = [taken for taken in times if taken > LIVE_DEADLINE_S]
    assert not missed, f"{len(missed)} live lines missed the 5 second deadline: {missed}"
    assert max(times) <= LIVE_DEADLINE_S
    assert overlapped, "The episode finished before the live lines were timed."


@pytest.mark.proves("T-SPK-08", "M4.9")
def test_a_live_line_that_misses_five_seconds_is_refused(
    studio: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = settings.provider()

    class Late:
        def __init__(self, pool: str = "background") -> None:
            self.pool = pool

        def capabilities(self) -> object:
            return real.capabilities()

        def synthesize(self, request: SpeechRequest) -> SpeechResult:
            time.sleep(5.2)
            return real.synthesize(request)

    monkeypatch.setattr(renders, "provider", Late)
    one = line("We", "have", "a", "question.")
    save(studio, [one])
    with pytest.raises(UnavailableError, match="deadline"):
        renders.render(studio, store(), one, "warm", pool="live")


@pytest.mark.proves("M4.9")
def test_a_voice_change_puts_the_lines_ahead_on_the_live_queue(studio: Engine) -> None:
    version = publish(studio)
    with studio.begin() as connection:
        listener = connection.execute(
            text("select id from listener where name = 'ana'")
        ).scalar_one()
        branch = open_branch(connection, version, listener)
        seen = connection.execute(
            text("select version from branch where id = :id"), {"id": branch}
        ).scalar_one()
        voices = {"host_a": "calm", "host_b": "clear"}
        next_version = change_voices(connection, branch, listener, seen, voices)
        queue_voices(connection, branch, next_version)
    drain(studio, "live")
    with studio.connect() as connection:
        live = connection.execute(
            text("select state from job where kind = 'voice_ahead'")
        ).scalar_one()
        bulk = connection.execute(
            text("select state from job where kind = 'voice_audio'")
        ).scalar_one()
        ready = connection.execute(
            text("select count(*) from audio_render where voice = 'calm' and state = 'finished'")
        ).scalar_one()
    assert live == "done"
    assert bulk == "queued"
    assert ready >= 1
