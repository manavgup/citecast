"""The transcript equals the script, and changed words are heard in the finished sound (M4.13)."""

import pytest
from sqlalchemy import Engine, text

from api.episodes import sample
from api.speech import audio, settings
from api.speech.contract import SpeechRequest, check
from api.speech.kokoro import KokoroProvider
from api.speech.listen import EVERY, compare, should_check
from api.speech.say import say
from api.tests.api_client import client
from api.tests.listening import Player, publish
from api.tests.test_speech import LINES

SPELLED = settings.raw()["pronunciations"]

# What the script says, and what a faulty voice says instead.
FAULTS = [
    # A dropped "not", or another word that turns the meaning round
    ("The standard change may not skip the review.", "The standard change may skip the review."),
    ("The agent did not merge the request.", "The agent did merge the request."),
    ("You can't approve your own change.", "You can approve your own change."),
    ("Nothing ships without a review.", "Nothing ships with a review."),
    ("Stop the release unless the tests pass.", "Stop the release if the tests pass."),
    ("This is not investment advice.", "This is investment advice."),
    ("It never leaves our servers.", "It leaves our servers."),
    # Wrong numbers
    ("Revenue rose by 8% this year.", "Revenue rose by 18% this year."),
    ("The bank set aside $72.2 billion.", "The bank set aside $72.2 million."),
    ("The ratio stayed at 17.4% in the quarter.", "The ratio stayed at 17.5% in the quarter."),
    ("The rule starts on December 3, 2026.", "The rule starts on December 13, 2026."),
    ("We need 2,600 people for this plan.", "We need 2,900 people for this plan."),
    ("The plan covers 50 banks.", "The plan covers 15 banks."),
    ("Profit went from $1 million to $2 million.", "Profit went from $1 million to $3 million."),
    # Missing words
    ("Only approved vendors may see customer data.", "Only vendors may see customer data."),
    ("Every pull request needs a human reviewer.", "Every pull request needs a reviewer."),
    ("The pipeline stops after two failed tests.", "The pipeline stops after two tests."),
    ("A reviewer checks the security settings first.", "A reviewer checks the settings first."),
    ("The team rejected the risky change.", "The team rejected the change."),
    ("Keep a written record of each decision.", "Keep a record."),
]


def _spoken(line: str) -> str:
    return say(tuple(line.split()), SPELLED).text


@pytest.mark.voices
@pytest.mark.proves("T-SPK-12", "M4.13")
def test_twenty_faulty_recordings_are_all_caught_and_the_right_ones_pass() -> None:
    from tools.listen_back import hear

    provider = KokoroProvider()

    def said(line: str, voice: str) -> str:
        request = SpeechRequest(_spoken(line), voice)
        made = provider.synthesize(request)
        return hear(audio.finish(made.samples, check(request, made)).samples)

    assert len(FAULTS) == 20
    missed: list[str] = []
    accused: list[str] = []
    for number, (right, faulty) in enumerate(FAULTS):
        assert right != faulty
        voice = ("am_michael", "af_heart")[number % 2]
        heard = said(faulty, voice)
        if not compare(_spoken(right), heard, SPELLED).serious:
            missed.append(f"{right} | {heard}")
        heard = said(right, voice)
        if compare(_spoken(right), heard, SPELLED).serious:
            accused.append(f"{right} | {heard}")
    assert (missed, accused) == ([], [])


@pytest.mark.proves("M4.13")
@pytest.mark.parametrize(("right", "faulty"), FAULTS)
def test_the_comparison_finds_each_fault_in_a_perfect_transcript(right: str, faulty: str) -> None:
    assert compare(_spoken(right), faulty, SPELLED).serious
    assert not compare(_spoken(right), right, SPELLED).serious


@pytest.mark.proves("M4.13")
@pytest.mark.parametrize(
    ("script", "heard"),
    [
        ("Our CI/CD run cost $1.2 million.", "Our CICD run costs $1.2 million."),
        ("RBC's CET1 ratio rose by 8%.", "RBC's CET1 ratio rose by eight per cent."),
        ("It was made in 2007.", "It was made in 2,007."),
        ("It came 1st, then 22nd.", "It came first, then twenty-second."),
        ("It saves $4.50 each time.", "It saves$4.50 each time."),
        ("The U.S. region didn't change.", "The US region did not change."),
        ("It was 3 billion U.S. dollars.", "It was $3 billion U.S. dollars."),
        ("It was up from 2.7 billion.", "It was up from $2.7 billion."),
        ("The pitchbooks are ready.", "The pitch books are ready."),
        ("Every pull request waits.", "Every poll request waits."),
    ],
)
def test_the_same_words_written_another_way_are_not_a_fault(script: str, heard: str) -> None:
    assert not compare(_spoken(script), heard, SPELLED).serious


@pytest.mark.proves("M4.13")
def test_a_small_difference_is_only_recorded() -> None:
    found = compare("Every pull request waits.", "Every poll request waits.", SPELLED)
    assert found.small == ("pull -> poll",) and found.serious == ()


@pytest.mark.proves("M4.13")
def test_lines_that_matter_are_always_checked_and_some_of_the_others() -> None:
    assert all(should_check(_spoken(right)) for right, _ in FAULTS[:14])
    plain = [f"The {a} team likes the {b} plan." for a in COLOURS for b in COLOURS]
    checked = sum(map(should_check, plain))
    assert 0 < checked < 3 * len(plain) / EVERY
    assert checked == sum(map(should_check, plain)), "The same lines each time"


COLOURS = "red blue green grey black white brown pink gold silver violet orange amber teal".split()


@pytest.mark.proves("T-SPK-06", "M4.13")
def test_the_transcript_is_the_script_word_for_word(studio: Engine) -> None:
    raw = sample.read().model_dump()
    lines = [
        {"id": f"l{n}", "speaker": ("host_a", "host_b")[n % 2], "sentences": [[line]]}
        for n, line in enumerate(LINES)
    ]
    raw |= {"slug": "lines", "links": [], "answers": []}
    raw["chapters"] = [{"title": "All of them", "segments": lines}]
    player = Player(client("ana"), studio, publish(studio, sample.Sample(**raw))).open()
    assert len(set(LINES)) == 200
    assert player.spoken() == LINES
    query = """
        select r.script_text, r.spoken_text from audio_render r
        join segment_version s on s.id = r.segment_version_id where s.speaker_id <> 'preview'
    """
    with studio.connect() as connection:
        stored = {row.script_text: row.spoken_text for row in connection.execute(text(query))}
    assert stored == {line: _spoken(line) for line in LINES}
    assert sum(script != spoken for script, spoken in stored.items()) > 100
