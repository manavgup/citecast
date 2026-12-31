"""One suite that every speech engine must pass, and how stored audio is made and reused."""

import array
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from api.episodes import sample
from api.playback.answers import save_segments
from api.playback.model import Segment, Sentence
from api.speech import audio, renders, settings, word_times
from api.speech.contract import (
    SAMPLE_RATE,
    BadOutputError,
    RejectedError,
    SpeechProvider,
    SpeechRequest,
    SpeechResult,
    SpokenWord,
    UnavailableError,
    check,
)
from api.speech.kokoro import KokoroProvider
from api.speech.say import say
from api.storage import store
from api.tests import speech_server

SUBJECTS = [
    "The CI/CD pipeline",
    "A reviewer",
    "Our API",
    'The "standard" change',
    "RBC's CET1 ratio",
    "Every pull request",
    "The U.S. region",
    "An AI agent",
    "Return on equity",
    "The team's plan",
]
ENDINGS = [
    "rose by 8%.",
    "cost $72.2 billion.",
    "waits until December 3, 2026.",
    "didn't change; it stayed at 17.4%.",
    "needs 2,600 people, or more.",
    "is ready!",
    "failed twice in Q4.",
    "has no owner?",
    'is called "low risk" here.',
    "came 1st, then 22nd.",
    "moved from 12.5% to 13.5%.",
    "saves $4.50 each time.",
    "may never approve one.",
    "covers 50 banks (not all of them).",
    "is on the pre-approved list.",
    "went from $1 million to $1 billion.",
    "stops the change, even if it looks unrelated.",
    "was made in 2007.",
    "helps, but it isn't enough.",
    "is over.",
]
LINES = [f"{subject} {ending}" for subject in SUBJECTS for ending in ENDINGS]


# Only the real voices prove these. The test tones pass the same suite, but prove nothing about it.
REAL = [pytest.mark.voices, pytest.mark.proves("T-SPK-02", "T-SPK-11", "M4.4", "M4.6")]
SWITCH = pytest.mark.proves("T-SPK-05", "M4.11")
ENGINES = [
    pytest.param(("fake", ""), id="fake"),
    pytest.param(("kokoro", ""), id="kokoro", marks=[*REAL, SWITCH]),
    # The same endpoint in front of the tones, and of the real voices.
    pytest.param(("openai_compatible", "fake"), id="server-with-tones"),
    pytest.param(("openai_compatible", "kokoro"), id="server-with-voices", marks=[*REAL, SWITCH]),
]


@pytest.fixture(params=ENGINES)
def engine_to_test(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[SpeechProvider, list[str]]]:
    """Chosen by the environment only, as in a real installation."""
    name, behind = request.param
    monkeypatch.setenv("SPEECH_PROVIDER", name)
    settings.settings.cache_clear()
    settings.provider.cache_clear()
    with speech_server.running(behind or "fake") as server:
        monkeypatch.setenv("SPEECH_ADDRESS", server.address)
        monkeypatch.setenv("SPEECH_MODEL", "test-1")
        yield settings.provider(), list(settings.settings().voices.values())
        assert bool(server.asked) is bool(behind)
    settings.settings.cache_clear()
    settings.provider.cache_clear()


@pytest.mark.proves("M4.1")
def test_every_engine_gives_audio_with_a_time_for_each_word(
    engine_to_test: tuple[SpeechProvider, list[str]],
) -> None:
    provider, voices = engine_to_test
    can = provider.capabilities()
    assert can.provider and can.model_version and not can.commercial
    assert set(voices) <= set(can.voices)
    pronunciations = settings.raw()["pronunciations"]
    assert len(set(LINES)) == 200
    for number, line in enumerate(LINES):
        spoken = say(tuple(line.split()), pronunciations)
        request = SpeechRequest(spoken.text, voices[number % len(voices)])
        made = word_times.with_times(request, provider.synthesize(request))
        words = check(request, made)
        seconds = len(made.samples) / 2 / SAMPLE_RATE
        # Not cut off, and not stuck.
        assert 0.12 < seconds / len(spoken.text.split()) < 1.2, line
        # It also measures the finished file, and refuses a wrong loudness or peak.
        done = audio.finish(made.samples, words)
        audio.for_player(done.samples)
        assert not any(done.samples[-2 * SAMPLE_RATE // 10 :]), "Silence at the end"
        start = array.array("h", done.samples[: 2 * SAMPLE_RATE * 6 // 100])
        assert max(map(abs, start)) > audio.QUIET * 32767, "No long silence at the start"


@pytest.mark.proves("M4.1")
def test_every_engine_refuses_the_same_things_and_repeats_itself(
    engine_to_test: tuple[SpeechProvider, list[str]],
) -> None:
    provider, voices = engine_to_test
    request = SpeechRequest("The same words, twice.", voices[0])
    assert provider.synthesize(request) == provider.synthesize(request)
    with pytest.raises(RejectedError):
        provider.synthesize(SpeechRequest("Hello.", "nobody"))


def _onset_ms(samples: bytes, after_ms: int = 0) -> int:
    import numpy

    audio_samples = numpy.frombuffer(samples, dtype="<i2")
    start = after_ms * SAMPLE_RATE // 1000
    loud = numpy.flatnonzero(numpy.abs(audio_samples[start:].astype("int32")) > audio.QUIET * 32767)
    assert len(loud), "The finished line has no sound after that point."
    return after_ms + int(loud[0] * 1000 / SAMPLE_RATE)


# Real voices only. Inside a phrase the 150 ms rule was measured once by forced alignment
# (docs/proofs/2026-12-31-word-times.md). This test keeps the times the player reads honest
# on every pull request: every word has a time, and a word after a pause starts with the sound.
PAUSE_LINES = [
    "Please stop the change, even if it looks unrelated.",
    "The CI/CD pipeline rose by 8%.",
    "A reviewer waits until December 3, 2026.",
    "RBC's CET1 ratio cost $72.2 billion.",
    "Our API is ready, but it isn't enough.",
    "The team's plan needs 2,600 people, or more.",
]


@pytest.mark.voices
@pytest.mark.proves("M4.5")
def test_kokoro_word_times_meet_the_150_ms_rule() -> None:
    provider = KokoroProvider()
    pronunciations = settings.raw()["pronunciations"]
    checked = 0
    for voice in ("af_heart", "am_michael"):
        for line in PAUSE_LINES:
            spoken = say(tuple(line.split()), pronunciations)
            made = provider.synthesize(SpeechRequest(spoken.text, voice))
            check(SpeechRequest(spoken.text, voice), made)
            assert made.words is not None
            done = audio.finish(made.samples, made.words)
            assert len(done.words) == len(spoken.text.split())
            last = 0
            for word in done.words:
                assert last <= word.start_ms <= word.end_ms <= done.duration_ms
                last = word.start_ms
            first_err = done.words[0].start_ms - _onset_ms(done.samples)
            assert abs(first_err) <= 150, (voice, line, first_err)
            checked += 1
            for before, word in zip(done.words, done.words[1:], strict=False):
                if word.start_ms - before.end_ms < 60:
                    continue
                err = word.start_ms - _onset_ms(done.samples, before.end_ms)
                assert abs(err) <= 150, (voice, line, err)
                checked += 1
            place = 0
            script_times: list[tuple[int, int]] = []
            for size in spoken.counts:
                script_times.append(
                    (done.words[place].start_ms, done.words[place + size - 1].end_ms)
                )
                place += size
            assert len(script_times) == len(line.split())
            flat = [time for pair in script_times for time in pair]
            assert flat == sorted(flat)
    assert checked >= 12


@pytest.mark.voices
@pytest.mark.proves("M4.4")
def test_a_line_longer_than_the_model_allows_is_joined() -> None:
    long = " ".join(["This sentence is said again and again."] * 25)
    request = SpeechRequest(long, "af_heart")
    made = KokoroProvider().synthesize(request)
    assert len(check(request, made)) == 175


@pytest.mark.voices
def test_estimated_word_times_are_as_good_as_the_spec_says() -> None:
    """ES-03 section 4 gives these numbers. They miss the 150 ms rule (M4.5), so this proves no
    task. It only stops them from getting worse."""
    provider = KokoroProvider()
    errors: list[int] = []
    for number, line in enumerate(
        line for file in sample.FILES for c in sample.read(file).chapters for line in c.segments
    ):
        words = tuple(word for sentence in line.sentences for word in sentence[0].split())
        text_ = say(words, settings.raw()["pronunciations"]).text
        made = provider.synthesize(SpeechRequest(text_, ("am_michael", "af_heart")[number % 2]))
        found = word_times.find(text_, made.samples)
        errors += [
            abs(a.start_ms - b.start_ms) for a, b in zip(found, made.words or (), strict=True)
        ]
    assert len(errors) > 800
    within = [sum(e <= limit for e in errors) / len(errors) for limit in (150, 300)]
    assert within[0] > 0.88 and within[1] > 0.98, within


@pytest.mark.voices
@pytest.mark.proves("T-SPK-01", "M4.12")
@pytest.mark.skipif(shutil.which("unshare") is None, reason="Needs Linux")
def test_a_whole_episode_is_made_with_no_network() -> None:
    # A new network namespace has no way out, not even to this machine.
    command = ["unshare", "--map-root-user", "--net", sys.executable, "-m"]
    keys = {name: value for name, value in os.environ.items() if "KEY" not in name}
    done = subprocess.run(
        [*command, "api.tests.offline_episode"],
        env=keys,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert int(done.stdout) > 200, "About four minutes of sound"


@pytest.mark.proves("M4.6")
def test_a_file_that_is_too_quiet_or_too_loud_is_refused() -> None:
    tone = settings.ADAPTERS["fake"]().synthesize(SpeechRequest("one two three four five", "low"))
    good = audio.finish(tone.samples, tone.words or ()).samples
    audio.for_player(good)
    numbers = array.array("h", good)
    quiet = array.array("h", (n // 2 for n in numbers)).tobytes()
    loud = array.array("h", (max(-32768, min(32767, n * 8)) for n in numbers)).tobytes()
    with pytest.raises(BadOutputError, match="loudness"):
        audio.for_player(quiet)
    with pytest.raises(BadOutputError, match=r"loudness|peak"):
        audio.for_player(loud)


@pytest.mark.proves("M4.6")
@pytest.mark.parametrize("length", [100, 250, 390, 395, 399, 401, 900, 1100])
def test_a_very_short_line_gets_the_same_loudness(length: int) -> None:
    tone = settings.ADAPTERS["fake"]().synthesize(SpeechRequest("a b c d e", "low"))
    part = tone.samples[: 48 * length]
    done = audio.finish(part, (SpokenWord(0, length),)).samples
    audio.for_player(done)
    assert abs(audio.measure(done * 20)[0] - audio.LOUDNESS) < 1


@pytest.mark.proves("M4.6")
def test_a_peak_just_over_the_limit_is_made_quieter(monkeypatch: pytest.MonkeyPatch) -> None:
    tone = settings.ADAPTERS["fake"]().synthesize(SpeechRequest("one two three four five", "low"))
    sound = audio.finish(tone.samples, tone.words or ()).samples
    # What one real line in 200 measures after encoding, and then the file as it is.
    first = [(-16.25, -0.96)]
    measure = audio.measure_file
    seen: list[tuple[float, float]] = []

    def measured(file: Path) -> tuple[float, float]:
        seen.append(first.pop() if first else measure(file))
        return seen[-1]

    normal = audio.for_player(sound)
    monkeypatch.setattr(audio, "measure_file", measured)
    assert audio.for_player(sound) != normal
    assert len(seen) == 2 and seen[1][1] <= audio.PEAK
    assert abs(seen[1][0] - audio.LOUDNESS) <= audio.TOLERANCE


def test_missing_voice_files_can_be_tried_again(tmp_path: Path) -> None:
    with pytest.raises(UnavailableError):
        KokoroProvider(tmp_path).synthesize(SpeechRequest("Hello.", "af_heart"))


def segment(*sentences: str, speaker: str = "host_a") -> Segment:
    lines = [Sentence(f"s{n}", tuple(words.split())) for n, words in enumerate(sentences, 1)]
    return Segment(uuid4(), speaker, "script", tuple(lines))


@pytest.fixture
def calls(studio: Engine, monkeypatch: pytest.MonkeyPatch) -> list[SpeechRequest]:
    """What the engine was asked to say. Anything found in the store is not here."""
    made: list[SpeechRequest] = []
    real = settings.provider()

    class Counting:
        def capabilities(self) -> Any:
            return real.capabilities()

        def synthesize(self, request: SpeechRequest) -> SpeechResult:
            made.append(request)
            return real.synthesize(request)

    def counting(_: bool = False) -> Counting:
        return Counting()

    monkeypatch.setattr(renders, "provider", counting)
    return made


def script(engine: Engine) -> list[Segment]:
    lines = [
        segment(*(s[0] for s in line.sentences), speaker=line.speaker)
        for chapter in sample.read().chapters
        for line in chapter.segments
    ]
    with engine.begin() as connection:
        save_segments(connection, lines)
    return lines


def render_all(engine: Engine, lines: list[Segment], voices: dict[str, str]) -> dict[Any, str]:
    return {
        line.id: renders.render(engine, store(), line, voices[line.speaker_id])["checksum"]
        for line in lines
    }


VOICES = {"host_a": "warm", "host_b": "bright"}


@pytest.mark.proves("M4.2")
def test_every_script_word_keeps_one_time(studio: Engine) -> None:
    line = segment(
        "Our CI/CD run cost $1.2 million on December 3, 2026.", '"It didn\'t stop," she said.'
    )
    with studio.begin() as connection:
        save_segments(connection, [line])
    row = renders.render(studio, store(), line, "warm")
    times = json.loads(store().read(row["timings_ref"]))["sentences"]
    assert [len(sentence["words"]) for sentence in times] == [10, 5]
    flat = [time for sentence in times for word in sentence["words"] for time in word]
    assert flat == sorted(flat)
    # "$1.2" and "million" are said as "one point two" and "million dollars".
    lengths = [end - start for start, end in times[0]["words"]]
    assert lengths[4] > lengths[3] and lengths[1] > lengths[0]
    assert row["spoken_text"].startswith("Our C I C D run cost one point two million dollars on")


@pytest.mark.proves("T-SPK-07", "M4.3")
def test_changing_one_pronunciation_renders_only_the_lines_with_that_word(
    studio: Engine, calls: list[SpeechRequest], monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = script(studio)
    before = render_all(studio, lines, VOICES)
    calls.clear()
    assert render_all(studio, lines, VOICES) == before
    assert calls == []
    known = settings.settings()
    changed = settings.Settings(
        known.provider, known.voices, known.labels, known.pronunciations | {"spec": "speck"}
    )

    def with_change(_: bool = False) -> settings.Settings:
        return changed

    monkeypatch.setattr(renders, "settings", with_change)
    render_all(studio, lines, VOICES)
    said = [" ".join(w for s in line.sentences for w in s.words) for line in lines]
    affected = [one for one in said if "spec" in one.replace(",", " ").replace(".", " ").split()]
    assert affected and len(affected) < len(lines)
    assert [call.spoken_text.replace("speck", "spec") for call in calls] == affected


@pytest.mark.proves("T-SPK-03", "M4.7")
def test_changing_one_voice_renders_only_that_speaker(
    studio: Engine, calls: list[SpeechRequest]
) -> None:
    lines = script(studio)
    before = render_all(studio, lines, VOICES)
    calls.clear()
    after = render_all(studio, lines, VOICES | {"host_b": "calm"})
    theirs = [line for line in lines if line.speaker_id == "host_b"]
    assert len(calls) == len(theirs) and {call.voice for call in calls} == {"deep"}
    for line in lines:
        assert (after[line.id] == before[line.id]) is (line.speaker_id == "host_a")
    # And back again: every file is still there.
    calls.clear()
    assert render_all(studio, lines, VOICES) == before
    assert calls == []


@pytest.mark.proves("M4.7")
def test_the_same_words_share_a_file_but_each_line_has_its_own_render(
    studio: Engine, calls: list[SpeechRequest], db: Connection
) -> None:
    lines = [segment("We have a question."), segment("We have a question.")]
    with studio.begin() as connection:
        save_segments(connection, lines)
    first, second = (renders.render(studio, store(), line, "warm") for line in lines)
    assert first["file_ref"] == second["file_ref"] and len(calls) == 1
    kept = hashlib.sha256(store().read(first["file_ref"])).hexdigest()
    assert kept == first["checksum"]
    rows = "select count(*) from audio_render where segment_version_id = any(:ids)"
    assert db.execute(text(rows), {"ids": [line.id for line in lines]}).scalar_one() == 2
