"""The live job: one question, from evidence to the listener's copy (ES-10 section 3).

The checked answer is saved before it is spoken, so a worker that takes over does not write it
again. A hand-written sample keeps its prepared answers.
"""

import json
import logging
import time
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import Connection, text

from api.database import engine
from api.models.contract import ModelError
from api.models.settings import model
from api.playback import answers, operations
from api.playback.answers import finish, insert_when_ready, make_audio, save_segments
from api.playback.model import Origin, Segment, Sentence
from api.playback.playlist import read_segments
from api.playback.questions import move
from api.questions.aloud import aloud
from api.questions.evidence import Evidence, gather
from api.questions.write import Answer, Reason, Timer, write
from api.speech.contract import SpeechError
from api.writing.claims import save_quote
from api.writing.script import NUMBERS, save_check
from workers.queue import Commit

ASKS, ANSWERS = "host_b", "host_a"
OPENING = "We have a question."
BRIDGE = "Thanks. Back to the episode."  # like a sample's, so that its audio is there already
REST = "The documents do not cover the rest of your question."
UNSUPPORTED = "We could not support the rest of the answer from the documents."
NOT_COVERED = "The documents do not cover that, so we will not guess."
# A longer line could take the voice too long (ES-03 section 9).
LINE_WORDS = 45

type Line = tuple[str, Origin, list[Sentence]]

log = logging.getLogger(__name__)


class EndedError(Exception):
    """The question was cancelled, or ran out of time."""


def answer(payload: dict[str, Any]) -> Commit:
    question = UUID(payload["question_id"])
    with engine().begin() as connection:
        # Not from "failed". Only the listener can ask to try again.
        move(connection, question, "preparing", only_from="captured")
        row = connection.execute(
            text("""
                select q.*, b.voices, b.episode_version_id, exists (select 1 from making m
                  where m.episode_version_id = b.episode_version_id) as made
                from question q join branch b on b.id = q.branch_id where q.id = :id
            """),
            {"id": question},
        ).one()
    if not row.made:
        return answers.answer(payload)
    if row.state != "preparing":
        return lambda _: None
    try:
        work = row.work or _prepare(row)
        _step(question, "speaking")
    except EndedError:
        return lambda _: None
    except (
        ModelError,
        operations.AnchorNotFoundError,
        operations.ParentNotFoundError,
    ) as error:
        log.warning("Question %s was not answered: %s", question, type(error).__name__)
        return lambda c: finish(c, question, "failed", {})
    return _speak(row, work)


def _step(question: UUID, step: str) -> None:
    query = "update question set step = :step where id = :id and state = 'preparing'"
    with engine().begin() as connection:
        if not connection.execute(text(query), {"id": question, "step": step}).rowcount:
            raise EndedError


def _prepare(row: Any) -> dict[str, Any]:
    """Finds, writes and checks. Saves the lines to say, and returns what is in `question.work`."""
    timer, times, started = Timer(), dict[str, float](), time.monotonic()

    def done(step: str, following: str) -> None:
        times[step] = round(time.monotonic() - started - sum(times.values()), 2)
        _step(row.id, following)

    _step(row.id, "finding")
    evidence = gather(row, timer.left())
    done("finding", "answering")
    written = write(evidence, timer, lambda: done("answering", "checking"))
    if isinstance(written, str):
        said = None
    else:
        try:
            said = aloud(row.text, evidence.words, evidence.pronunciations, timer.left())
        except ModelError:
            # Out of time. The answer is there, and matters more than its question said aloud.
            said = None
    done("checking", "checking")
    with engine().begin() as connection:
        query = "select state, work from question where id = :id for update"
        now = connection.execute(text(query), {"id": row.id}).one()
        if now.state != "preparing":
            raise EndedError
        if now.work:
            # Another worker was faster.
            return now.work
        work = _save(connection, row, evidence, written, said) | {"times": times}
        connection.execute(
            text("update question set work = :work where id = :id"),
            {"id": row.id, "work": json.dumps(work)},
        )
    return work


def _save(
    connection: Connection,
    row: Any,
    evidence: Evidence,
    written: Answer | Reason,
    said: str | None,
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    lines: list[Line]
    if model().about().test:
        result["test_model"] = True

    def fixed(speaker: str, origin: Origin, words: str) -> Line:
        return speaker, origin, [Sentence("s1", tuple(words.split()))]

    if isinstance(written, str):
        lines = [fixed(ANSWERS, "answer", NOT_COVERED)]
        result["reason"] = written
    else:
        lines = [fixed(ASKS, "acknowledgement", OPENING)]
        if said:
            lines.append(fixed(ASKS, "acknowledgement", said))
        for part in _lines(connection, written, evidence):
            lines.append((ANSWERS, "answer", part))
        if row.parent_question_id is None:
            lines.append(fixed(ASKS, "bridge", BRIDGE))
        if written.partly:
            result |= {"partly": True, "missing": written.missing}
        if later := written.later:
            result["later"] = {
                "segment_version_id": str(later.segment_version_id),
                "sentence_id": later.sentence_id,
                "chapter": later.chapter,
            }
    segments = [
        Segment(uuid5(row.id, f"live {n}"), speaker, origin, tuple(sentences))
        for n, (speaker, origin, sentences) in enumerate(lines)
    ]
    save_segments(connection, segments)
    if not isinstance(written, str):
        claims = dict.fromkeys(claim for one in written.sentences for claim in one.claims)
        for segment in segments:
            if any(sentence.citations for sentence in segment.sentences):
                save_check(connection, segment.id, "passed", claims)
    return {"lines": [str(segment.id) for segment in segments], "result": result}


def _lines(connection: Connection, written: Answer, evidence: Evidence) -> list[list[Sentence]]:
    """The checked sentences, then our own words about what is missing or comes later."""
    texts: list[tuple[str, tuple[str, ...]]] = []
    for one in written.sentences:
        quote = one.passage and save_quote(connection, one.passage, (one.first, one.past))
        texts.append((one.text, (str(quote),) if quote else ()))
    if written.partly:
        texts.append((UNSUPPORTED if written.dropped else REST, ()))
    if later := written.later:
        number = NUMBERS[later.chapter] if later.chapter < len(NUMBERS) else str(later.chapter)
        where = (
            f"in chapter {number}" if later.chapter != evidence.chapter else "later in this chapter"
        )
        texts.append((f"There is more on this {where}.", ()))
    lines: list[list[Sentence]] = [[]]
    for words, quotes in texts:
        parts = tuple(words.split())
        if lines[-1] and sum(len(s.words) for s in lines[-1]) + len(parts) > LINE_WORDS:
            lines.append([])
        lines[-1].append(Sentence(f"s{len(lines[-1]) + 1}", parts, quotes))
    return lines


def _speak(row: Any, work: dict[str, Any]) -> Commit:
    result = work["result"]
    with engine().connect() as connection:
        lines = read_segments(connection, [UUID(key) for key in work["lines"]])
    text_of = " ".join(
        w for s in lines if s.origin == "answer" for x in s.sentences for w in x.words
    )
    covered = "reason" not in result
    try:
        make_audio(lines, row.voices, row.episode_version_id)
    except SpeechError as error:
        log.warning("Question %s has no audio: %s", row.id, type(error).__name__)
        if covered:
            return lambda c: finish(c, row.id, "text_only", result | {"text": text_of})
    if not covered:
        told = result | {"text": text_of, "lines": work["lines"]}
        return lambda c: finish(c, row.id, "not_covered", told)
    return insert_when_ready(row, lines, result)


def gave_up(connection: Connection, question: UUID) -> None:
    """After the job's last try. A question is never left waiting (ASK-002)."""
    finish(connection, question, "failed", {})
