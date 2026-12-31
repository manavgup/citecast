"""Asks a real model the owner's own questions, and prints a table for a person to judge.

    make measure

Questions go through the same search, writing and checks as a listener's. Nothing is saved or
spoken, and nothing is sent except to the models that .env names. T-ASK-14 and T-ASK-15 in ES-10
use it.
"""

import sys
import time
import tomllib
from collections.abc import Iterator
from statistics import median
from types import SimpleNamespace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import Connection, text

from api.database import engine
from api.models.contract import ModelError
from api.models.settings import model
from api.playback.playlist import read_items
from api.questions.evidence import Evidence, gather
from api.questions.write import Answer, Timer, write
from api.speech.settings import settings
from api.writing.checks import Sentence, Source, check_line, names_in

NAMES = {"not_in_documents": "not covered", "not_supported": "not covered (failed the checks)"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Question(Strict):
    ask: str
    expect: Literal["covered", "partly", "not covered"]
    after: str = ""  # some words of the line that was just heard


class Line(Strict):
    say: str
    source: str
    expect: Literal["passes", "fails"]


class Wanted(Strict):
    podcast: str = ""  # its title. The newest one, if it is empty
    questions: list[Question] = []
    lines: list[Line] = []


class CannotMeasureError(Exception):
    """The message is for the person who runs it."""


def row(*cells: object) -> str:
    return "| " + " | ".join(" ".join(str(c).replace("|", "/").split()) for c in cells) + " |"


def _place(connection: Connection, title: str) -> Any:
    query = """
        select b.id as branch_id, v.id as episode_version_id, v.title from episode_version v
        join making m on m.episode_version_id = v.id
        join branch b on b.episode_version_id = v.id and b.listener_id is null
        where v.published_at is not null and (:title = '' or v.title = :title)
        order by v.published_at desc limit 1
    """
    found = connection.execute(text(query), {"title": title}).one_or_none()
    if found is None:
        raise CannotMeasureError(
            "There is no published podcast with this title. Publish one first."
        )
    return found


def _asked(place: Any, question: Question) -> Any:
    """As if a listener had asked it there. Nothing is stored."""
    with engine().connect() as connection:
        items = read_items(connection, place.branch_id)
    lines = [(i, s) for i in items for s in i.sentences]
    wanted = question.after.casefold()
    # Without a place, it is asked at the end, when everything has been heard.
    item, sentence = next(
        (one for one in lines if wanted and wanted in " ".join(one[1].words).casefold()), lines[-1]
    )
    if wanted and wanted not in " ".join(sentence.words).casefold():
        raise CannotMeasureError(f"No sentence of the podcast has these words: {question.after}")
    return SimpleNamespace(
        text=question.ask,
        branch_id=place.branch_id,
        episode_version_id=place.episode_version_id,
        parent_question_id=None,
        anchor_segment_version_id=item.segment.id,
        anchor_sentence_id=sentence.id,
        anchor_word=0,
    )


def _result(evidence: Evidence, found: Answer | str) -> tuple[str, str, str]:
    if isinstance(found, str):
        return NAMES[found], "", ""
    passages = {one.id: one for one in evidence.passages.values()}
    sources = [
        f"{passages[s.passage].document}: “{passages[s.passage].text[s.first : s.past]}”"
        for s in found.sentences
        if s.passage
    ]
    said = " ".join(sentence.text for sentence in found.sentences)
    missing = f" [Missing: {found.missing or 'not said'}]" if found.partly else ""
    return "partly" if found.partly else "covered", said + missing, " ".join(sources)


def _questions(wanted: Wanted) -> Iterator[str]:
    with engine().connect() as connection:
        place = _place(connection, wanted.podcast)
    yield f"## Questions about “{place.title}”\n"
    yield row("", "Question", "Expected", "Got", "Answer", "Source", "Seconds", "Right?")
    yield row(*["---"] * 8)
    same, times = 0, list[float]()
    for number, question in enumerate(wanted.questions, 1):
        asked, started = _asked(place, question), time.monotonic()
        try:
            timer = Timer()
            evidence = gather(asked, timer.left())
            got, said, sources = _result(evidence, write(evidence, timer))
        except ModelError as error:
            got, said, sources = f"no answer ({type(error).__name__})", "", ""
        times.append(time.monotonic() - started)
        same += got.startswith(question.expect)
        yield row(number, question.ask, question.expect, got, said, sources, f"{times[-1]:.1f}", "")
    yield (
        f"\n{same} of {len(times)} have the kind that you expected. Typical time:"
        f" {median(times):.1f} s, longest: {max(times):.1f} s, without the voice.\n"
    )


def _lines(wanted: Wanted) -> Iterator[str]:
    yield "## Lines, checked against their source\n"
    yield row("", "Line", "Source", "Expected", "Got", "Why", "Right?")
    yield row(*["---"] * 7)
    same = 0
    for number, line in enumerate(wanted.lines, 1):
        source = Source(passage=line.source, document="", quote=line.source)
        known, say = names_in([line.source]), settings().pronunciations
        sentence = Sentence(line.say, ("s",))
        try:
            problems = check_line([sentence], {"s": source}, known, say, 60).problems
            got = "fails" if problems else "passes"
            why = "; ".join(f"{p.code}: {p.detail}" for p in problems)
        except ModelError as error:
            got, why = "no answer", type(error).__name__
        same += got == line.expect
        yield row(number, line.say, line.source, line.expect, got, why, "")
    yield f"\n{same} of {len(wanted.lines)} came out as you expected.\n"


def measure(file: bytes) -> Iterator[str]:
    try:
        wanted = Wanted.model_validate(tomllib.loads(file.decode()))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, ValidationError) as error:
        raise CannotMeasureError(f"measure.toml has a mistake.\n{error}") from None
    about = model().about()
    yield f"Model: {about.model}" + (f" at {about.host}" if about.host else ", not a real one")
    yield "A person fills in the last column: is it right, and does the source support it?\n"
    if wanted.questions:
        yield from _questions(wanted)
    if wanted.lines:
        yield from _lines(wanted)


def main() -> int:
    try:
        for line in measure(sys.stdin.buffer.read()):
            print(line, flush=True)
    except (CannotMeasureError, ModelError) as error:
        print(f"Cannot measure. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
