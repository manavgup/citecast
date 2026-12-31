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
from api.speech import audio, renders, settings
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
from api.tests.openai_speech import serve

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


@pytest.fixture(
    params=[
        pytest.param("fake"),
        pytest.param("openai_compatible"),
        pytest.param("kokoro", marks=REAL),
    ]
)
def engine_to_test(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[SpeechProvider, list[str]]]:
    name: str = request.param
    raw = settings.read(settings.raw(), name)
    voices = list(raw.voices.values())
    if name != "openai_compatible":
        yield settings.ADAPTERS[name](), voices
        return
    with serve(tuple(voices)) as endpoint:
        monkeypatch.setenv("SPEECH_ENDPOINT", endpoint)
        yield settings.ADAPTERS[name](), voices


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
        made = provider.synthesize(request)
        check(request, made)
        seconds = len(made.samples) / 2 / SAMPLE_RATE
        # Not cut off, and not stuck.
        assert 0.12 < seconds / len(spoken.text.split()) < 1.2, line
        # It also measures the finished file, and refuses a wrong loudness or peak.
        done = audio.finish(made.samples, made.words)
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


@pytest.mark.voices
@pytest.mark.proves("M4.4")
def test_a_line_longer_than_the_model_allows_is_joined() -> None:
    long = " ".join(["This sentence is said again and again."] * 25)
    request = SpeechRequest(long, "af_heart")
    made = KokoroProvider().synthesize(request)
    check(request, made)
    assert len(made.words) == 175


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
    good = audio.finish(tone.samples, tone.words).samples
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
    sound = audio.finish(tone.samples, tone.words).samples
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

    monkeypatch.setattr(renders, "provider", Counting)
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
    monkeypatch.setattr(renders, "settings", lambda: changed)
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


ADAPTERS = ("kokoro", "openai_compatible", "fake")
ROOT = Path(__file__).resolve().parents[2]


def _suite(provider: SpeechProvider, voices: list[str]) -> None:
    """The checks every engine meets in the shared suite."""
    can = provider.capabilities()
    assert can.provider and can.model_version and not can.commercial
    assert set(voices) <= set(can.voices)
    pronunciations = settings.raw()["pronunciations"]
    for number, line in enumerate(LINES):
        spoken = say(tuple(line.split()), pronunciations)
        request = SpeechRequest(spoken.text, voices[number % len(voices)])
        made = provider.synthesize(request)
        check(request, made)
        seconds = len(made.samples) / 2 / SAMPLE_RATE
        assert 0.12 < seconds / len(spoken.text.split()) < 1.2, line
        done = audio.finish(made.samples, made.words)
        audio.for_player(done.samples)


@pytest.mark.proves("T-SPK-05", "M4.11")
def test_switching_between_kokoro_and_openai_compatible_is_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = settings.raw()
    kokoro = settings.read(found, "kokoro")
    compatible = settings.read(found, "openai_compatible")
    assert kokoro.provider == "kokoro" and compatible.provider == "openai_compatible"
    assert set(kokoro.voices) == set(compatible.voices)
    assert set(kokoro.voices.values()).isdisjoint(compatible.voices.values())
    assert settings.ADAPTERS["kokoro"] is KokoroProvider
    with serve(tuple(compatible.voices.values())) as endpoint:
        monkeypatch.setenv("SPEECH_ENDPOINT", endpoint)
        engine = settings.ADAPTERS["openai_compatible"]()
        assert engine.capabilities().provider == "openai_compatible"
        _suite(engine, list(compatible.voices.values()))
        request = SpeechRequest("The same words, twice.", next(iter(compatible.voices.values())))
        assert engine.synthesize(request) == engine.synthesize(request)
        with pytest.raises(RejectedError):
            engine.synthesize(SpeechRequest("Hello.", "nobody"))
    # Kokoro stays selectable by the same configuration. Its 200-line suite is T-SPK-02.
    if (ROOT / "speech-files" / "kokoro-v1.0-lengths.onnx").is_file():
        spoken = say(("The", "same", "words,", "twice."), found["pronunciations"])
        request = SpeechRequest(spoken.text, next(iter(kokoro.voices.values())))
        check(request, settings.ADAPTERS["kokoro"]().synthesize(request))


@pytest.mark.proves("T-SPK-05", "M4.11")
def test_no_code_outside_the_adapters_names_a_provider() -> None:
    allowed = {
        ROOT / "api" / "speech" / "settings.py",
        ROOT / "api" / "speech" / "settings.toml",
        *(ROOT / "api" / "speech" / f"{name}.py" for name in ADAPTERS),
        ROOT / "api" / "speech" / "kokoro_sounds.json",
    }
    leaked: list[str] = []
    for folder in (ROOT / "api", ROOT / "workers", ROOT / "web"):
        for file in folder.rglob("*"):
            if file.suffix not in {".py", ".ts", ".tsx", ".toml", ".json"} or not file.is_file():
                continue
            if (
                "tests" in file.parts
                or "node_modules" in file.parts
                or file.name.endswith((".test.ts", ".test.tsx"))
                or file in allowed
            ):
                continue
            text = file.read_text(encoding="utf-8")
            for name in ADAPTERS:
                if name in text:
                    leaked.append(f"{file.relative_to(ROOT)} names {name}")
    assert leaked == []


@pytest.mark.proves("T-SPK-05", "M4.11")
def test_a_missing_speech_server_can_be_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPEECH_ENDPOINT", "http://127.0.0.1:1/v1")
    engine = settings.ADAPTERS["openai_compatible"]()
    voice = next(iter(settings.read(settings.raw(), "openai_compatible").voices.values()))
    with pytest.raises(UnavailableError):
        engine.synthesize(SpeechRequest("Hello.", voice))
