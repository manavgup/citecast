"""How the script is read aloud, and what an engine must return (ES-03 sections 3 and 5)."""

import time

import pytest
from sqlalchemy import Engine, text

from api.episodes import sample
from api.speech import audio, audio_jobs
from api.speech.contract import (
    BadOutputError,
    RejectedError,
    SpeechRequest,
    SpeechResult,
    SpokenWord,
    check,
)
from api.speech.fake import FakeProvider
from api.speech.kokoro import KokoroProvider
from api.speech.say import CannotSayError, say
from api.speech.settings import read, settings
from api.tests import listening
from workers import queue

WORDS = {"CET1": "C E T one", "CI/CD": "C I C D", "U.S.": "U S", "ROE": "R O E"}


@pytest.mark.parametrize(
    ("script", "spoken"),
    [
        ("$72.2 billion, up 8%", "seventy-two point two billion dollars, up eight percent"),
        ("$22,847 million.", "twenty-two thousand eight hundred and forty-seven million dollars."),
        ("$1 billion", "one billion dollars"),
        ("$1 and $4.50", "one dollar and four dollars and fifty cents"),
        ("$1.2 or $3.05", "one point two dollars or three dollars and five cents"),
        ("2,600 people in 2026", "two thousand six hundred people in twenty twenty-six"),
        ("2000, 2007, 1905", "two thousand, two thousand seven, nineteen oh five"),
        ("12.5% to 13.05%", "twelve point five percent to thirteen point zero five percent"),
        ("The CET1's path", "The C E T one's path"),
        ("CI/CD, ROE?", "C I C D, R O E?"),
        ("the U.S. market.", "the U S market."),
        ('"Yes," he (really) said…', "Yes, he really said…"),
        ("don’t stop", "don't stop"),
        ("December 3, 2026", "December third, twenty twenty-six"),
        ("On May 21, we", "On May twenty-first, we"),
        ("by March 5", "by March fifth"),
        ("In March 5 Million", "In March five Million"),
        ("$5 million and $10 million", "five million dollars and ten million dollars"),
        ("In part, I agree", "In part, I agree"),
        ("in March. 12 banks", "in March. twelve banks"),
        ("In May, 12 banks", "In May, twelve banks"),
        ("In March 12% left", "In March twelve percent left"),
        ("$3.5 Billion", "three point five Billion dollars"),
        ("$1.50 or $1.01", "one dollar and fifty cents or one dollar and one cent"),
        ("$1.0 billion and $5.", "one point zero billion dollars and five dollars."),
        (
            "the 5th, 12th, 20th and 101st",
            "the fifth, twelfth, twentieth and one hundred and first",
        ),
        ("Q4 FY2026 and H1", "Q four F Y twenty twenty-six and H one"),
        ("In March 2,000 people", "In March two thousand people"),
        ("1,083 and 5 million", "one thousand eighty-three and five million"),
    ],
)
@pytest.mark.proves("M4.2")
def test_script_words_become_spoken_words(script: str, spoken: str) -> None:
    result = say(tuple(script.split()), WORDS)
    assert result.text == spoken
    assert len(result.counts) == len(script.split())
    assert sum(result.counts) == len(spoken.split())
    assert min(result.counts) >= 1


@pytest.mark.parametrize("word", ["A/B", "3x", "--", "US$3", "50¢", "~330", "Q12a", "1.2.3"])
@pytest.mark.proves("M4.2")
def test_what_no_rule_covers_is_refused_and_not_guessed(word: str) -> None:
    with pytest.raises(CannotSayError):
        say((word,), {})


@pytest.mark.proves("M4.2")
@pytest.mark.parametrize(
    "words",
    [
        "In May 5 people left.",
        "In December 3 of 10 failed.",
        "a loss (5%) this year",
        "($4) million",
        "Basel III rules",
        "Tier I capital",
        "agent 007",
        "since FY08",
        "a loss of ($4 million) this year",
        "Basel III-compliant banks",
        "Phase V starts",
        "World War I began",
        "Sept. 5, 2026",
        "on Dec 3",
        "$5 bn more",
        "between $5 and $10 million",
        "$3 billion U.S. dollars",
        "$5 US a share",
        "$5 hundred million",
        "$20 million-a-year",
    ],
)
def test_what_can_be_read_two_ways_is_refused(words: str) -> None:
    with pytest.raises(CannotSayError):
        say(tuple(words.split()), {})


def test_a_person_can_settle_what_is_unclear() -> None:
    words = tuple("Basel III rules".split())
    assert say(words, {"III": "three"}).text == "Basel three rules"


def test_the_local_voices_know_every_word_of_the_samples() -> None:
    """Without the model file: only the part that turns words into sounds."""
    reader = KokoroProvider()
    for file in sample.FILES:
        episode = sample.read(file)
        lines = [line for chapter in episode.chapters for line in chapter.segments]
        for line in [*lines, *(line for answer in episode.answers for line in answer.lines)]:
            for sentence in line.sentences:
                text = say(tuple(sentence[0].split()), settings().pronunciations).text
                assert len(reader._sounds(text)) == len(text.split())  # pyright: ignore[reportPrivateUsage]


def test_an_unknown_word_is_refused() -> None:
    with pytest.raises(RejectedError) as refused:
        KokoroProvider()._sounds("Hello Zqxv, and Blorfty.")  # pyright: ignore[reportPrivateUsage]
    assert refused.value.words == ("Zqxv", "Blorfty")
    assert "Zqxv" not in str(refused.value), "The message goes into logs."


REQUEST = SpeechRequest("one two", "low")


@pytest.mark.parametrize(
    "words",
    [
        (SpokenWord(0, 10),),
        (SpokenWord(20, 30), SpokenWord(0, 10)),
        (SpokenWord(0, 10), SpokenWord(10, 999_999)),
        (SpokenWord(0, 10), SpokenWord(30, 20)),
    ],
)
def test_wrong_times_are_refused(words: tuple[SpokenWord, ...]) -> None:
    good = FakeProvider().synthesize(REQUEST)
    check(REQUEST, good)
    with pytest.raises(BadOutputError):
        check(REQUEST, SpeechResult(good.samples, words))
    with pytest.raises(BadOutputError):
        check(REQUEST, SpeechResult(bytes(len(good.samples)), good.words))


def test_every_line_gets_the_same_loudness_and_silence() -> None:
    made = FakeProvider().synthesize(SpeechRequest("one two three four five six", "low"))
    quiet = bytes(24_000) + made.samples
    late = tuple(SpokenWord(w.start_ms + 500, w.end_ms + 500) for w in made.words or ())
    done = audio.finish(quiet, late)
    loudness, peak = audio.measure(done.samples)
    assert loudness == pytest.approx(audio.LOUDNESS, abs=1)
    assert peak <= audio.PEAK
    # Half a second of silence at the start is gone, and the word times moved with it.
    assert done.words[0].start_ms <= audio.START_MS + 1
    assert done.duration_ms == pytest.approx(
        done.words[-1].end_ms + audio.END_MS, abs=audio.START_MS
    )
    with pytest.raises(BadOutputError):
        audio.finish(bytes(48_000), late)


def test_the_file_for_the_player_is_as_long_as_the_sound() -> None:
    made = FakeProvider().synthesize(SpeechRequest("one two three four five six", "low"))
    sound = audio.finish(made.samples, made.words or ()).samples
    file = audio.for_player(sound)
    assert file == audio.for_player(sound), "The same sound is the same file"
    assert file[4:8] == b"ftyp"


def test_bad_settings_are_refused() -> None:
    voice = {"label": "A", "licence": "MIT", "fake": "low"}
    good = {"provider": "fake", "voices": {"warm": voice}, "pronunciations": {}}
    assert read(good, None).voice("warm") == "low"
    with pytest.raises(RejectedError):
        read(good, None).voice("other")
    for voices in ({"a": voice, "b": voice}, {"a": voice | {"licence": ""}}):
        with pytest.raises(ValueError):
            read(good | {"voices": voices}, None)
    with pytest.raises(ValueError):
        read(good, "unknown")
    with pytest.raises(ValueError):
        read(good | {"pronunciations": {"two words": "x"}}, None)


@pytest.mark.usefixtures("people")
def test_audio_that_failed_can_be_made_again(
    studio: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise RejectedError("Broken")

    with monkeypatch.context() as patch:
        patch.setattr(audio_jobs, "render", broken)
        patch.setattr(queue, "RETRY_SECONDS", {"live": 0, "background": 0})
        version = listening.publish(studio)
    # The episode's own jobs. The voices' previews are made by others.
    states = text(
        "select state, count(*) from job where kind <> 'catalogue_audio'"
        " group by state order by state"
    )
    published = text("select published_at is not null from episode_version where id = :v")
    with studio.connect() as connection:
        assert [tuple(row) for row in connection.execute(states)] == [("failed", 4)]
        assert connection.execute(published, {"v": version}).scalar_one() is False
    assert listening.publish(studio) == version
    with studio.connect() as connection:
        assert [tuple(r) for r in connection.execute(states)] == [("done", 4), ("failed", 4)]
        assert connection.execute(published, {"v": version}).scalar_one() is True
    # Once more changes nothing.
    listening.publish(studio)
    with studio.connect() as connection:
        assert [tuple(r) for r in connection.execute(states)] == [("done", 4), ("failed", 4)]


def test_a_long_row_of_marks_is_not_slow() -> None:
    before = time.monotonic()
    with pytest.raises(CannotSayError):
        say(("!" * 200_000 + "#",), {})
    assert time.monotonic() - before < 1
