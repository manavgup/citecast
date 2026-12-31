"""T-SPK-06 and T-SPK-12: the transcript is the script, and a sampled check hears the audio."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text

from api.episodes import sample
from api.playback.answers import save_segments
from api.playback.model import Segment, Sentence
from api.speech import audio, renders, settings
from api.speech.say import say
from api.storage import store
from api.tests.listening import Player, publish
from api.tests.test_speech import LINES

# The same 200 lines the speech engines already say, with numbers, acronyms and quotes.
assert len(LINES) == 200
assert len(set(LINES)) == 200


def _segment(line: str, speaker: str = "host_a") -> Segment:
    return Segment(uuid4(), speaker, "script", (Sentence("s1", tuple(line.split())),))


def _episode(lines: list[str]) -> sample.Sample:
    return sample.Sample(
        about="Two hundred lines for the transcript check.",
        slug="two-hundred-lines",
        title="Two hundred lines",
        voices={"host_a": "warm", "host_b": "bright"},
        sources=[],
        links=[],
        chapters=[
            sample.Chapter(
                title="Every line",
                segments=[
                    sample.Segment(
                        id=f"l{number:03d}",
                        speaker="host_a" if number % 2 == 0 else "host_b",
                        sentences=[[line]],
                    )
                    for number, line in enumerate(lines)
                ],
            )
        ],
    )


@pytest.mark.proves("T-SPK-06", "M4.13")
def test_the_transcript_equals_the_script_exactly_for_200_lines(
    studio: Engine, player: Player
) -> None:
    """SPK-007: the player shows the script, and the spoken text is stored beside it."""
    version = publish(studio, _episode(LINES))
    shown = Player(player.http, studio, version).open()
    displayed = [
        " ".join(
            word
            for sentence in shown.playlist["segments"][item["segment_version_id"]]
            for word in sentence["words"]
        )
        for item in shown.items
    ]
    assert displayed == LINES

    with studio.connect() as connection:
        rows = connection.execute(
            text("""
                select script_text, spoken_text from audio_render
                where state = 'finished' and script_text = any(:lines)
            """),
            {"lines": LINES},
        ).all()
    stored = {row.script_text: row.spoken_text for row in rows}
    assert set(stored) == set(LINES)
    pronunciations = settings.settings().pronunciations
    changed = 0
    for line in LINES:
        spoken = say(tuple(line.split()), pronunciations).text
        assert stored[line] == spoken
        if spoken != line:
            changed += 1
            assert displayed[LINES.index(line)] == line
    assert changed > 50


@pytest.mark.proves("T-SPK-06", "M4.13")
def test_a_rendered_line_keeps_the_script_and_the_spoken_text_apart(studio: Engine) -> None:
    line = _segment("Our CI/CD run cost $1.2 million on December 3, 2026.")
    with studio.begin() as connection:
        save_segments(connection, [line])
    row = renders.render(studio, store(), line, "warm")
    script = " ".join(word for sentence in line.sentences for word in sentence.words)
    assert row["script_text"] == script
    assert row["spoken_text"] != script
    assert "C I C D" in row["spoken_text"]
    times = json.loads(store().read(row["timings_ref"]))
    assert [len(sentence["words"]) for sentence in times["sentences"]] == [
        len(line.sentences[0].words)
    ]


# Twenty planted faults: missing words, wrong numbers, and a dropped "not" or "unless".
PLANTED: list[tuple[str, str, str]] = [
    ("missing", "The pipeline rose by eight percent after the review.", "The pipeline rose."),
    ("missing", "Two people review every pull request before it lands.", "Two people review."),
    (
        "missing",
        "Watch the change for thirty minutes after the release.",
        "Watch the change after the release.",
    ),
    ("missing", "A standard change is on the pre-approved list today.", "A change is on the list."),
    ("missing", "The reviewer must not have worked on the change.", "The reviewer worked."),
    ("missing", "Keep every finished file and never rewrite it later.", "Keep every file later."),
    ("missing", "The hosts explain both sides of the conflict clearly.", "The hosts explain."),
    ("number", "Revenue rose by eight percent in the last year.", "Revenue rose by nine percent."),
    (
        "number",
        "The run cost seventy-two point two billion dollars.",
        "The run cost seventy-two point three billion dollars.",
    ),
    ("number", "It stayed at seventeen point four percent.", "It stayed at seventeen point five."),
    ("number", "The team needs two thousand six hundred people.", "The team needs two thousand."),
    (
        "number",
        "Return on equity moved from twelve point five percent.",
        "Return on equity moved from thirteen percent.",
    ),
    ("number", "They save four dollars and fifty cents each time.", "They save five dollars."),
    (
        "number",
        "The change was made in two thousand seven.",
        "The change was made in two thousand eight.",
    ),
    (
        "negative",
        "The ratio did not change after the update.",
        "The ratio did change after the update.",
    ),
    ("negative", "Do not merge until the check passes.", "Do merge until the check passes."),
    (
        "negative",
        "It isn't enough to watch the first hour.",
        "It is enough to watch the first hour.",
    ),
    ("negative", "No meeting is needed for a standard change.", "A meeting is needed."),
    (
        "negative",
        "There is no meeting unless it touches customer data.",
        "There is no meeting if it touches customer data.",
    ),
    (
        "negative",
        "The agent may never approve a spec alone.",
        "The agent may approve a spec alone.",
    ),
]
assert len(PLANTED) == 20
assert {kind for kind, _, _ in PLANTED} == {"missing", "number", "negative"}


class Planted:
    """Hears the words we planted, as a transcriber would after a faulty render."""

    def __init__(self, text: str) -> None:
        self.text = text

    def hear(self, samples: bytes) -> str:
        assert samples
        return self.text


@pytest.mark.proves("T-SPK-12", "M4.13")
def test_twenty_faulty_renders_are_caught_when_checked(studio: Engine) -> None:
    from api.speech.check import inspect

    caught = 0
    for kind, spoken, heard in PLANTED:
        line = _segment(spoken)
        with studio.begin() as connection:
            save_segments(connection, [line])
        row = renders.render(studio, store(), line, "warm")
        times = json.loads(store().read(row["timings_ref"]))
        samples = audio.from_wav(store().read(times["master_ref"]))
        report = inspect(samples, spoken, spoken, Planted(heard))
        assert report.caught, f"{kind} was missed: {spoken!r} heard as {heard!r}"
        if kind in {"number", "negative"}:
            assert report.failed, f"{kind} must fail the line: {spoken!r}"
        caught += 1
    assert caught == 20


@pytest.mark.proves("T-SPK-12", "M4.13")
def test_a_true_hearing_passes_and_a_small_slip_is_only_recorded() -> None:
    from api.speech.check import compare

    spoken = "The pipeline rose after the review."
    same = compare(spoken, spoken, spoken)
    assert not same.caught and not same.failed
    slip = compare(spoken, "The pipeline rose after the reviews.", spoken)
    assert not slip.failed
    assert slip.notes


@pytest.mark.proves("M4.13")
def test_a_line_with_a_number_is_always_checked_and_others_are_sampled() -> None:
    from api.speech.check import needs_check

    assert needs_check("Revenue rose by 8%.", "abc", must_keep=False)
    assert needs_check("Keep the rule.", "abc", must_keep=True)
    keys = [f"{n:08x}" + "0" * 56 for n in range(200)]
    sampled = [key for key in keys if needs_check("The hosts agree.", key, must_keep=False)]
    assert 1 <= len(sampled) <= 20
    assert sampled == [key for key in keys if needs_check("The hosts agree.", key, must_keep=False)]
