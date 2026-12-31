"""Phase 1 answers: written by hand, with the episode, for a fixed set of questions (M3.14).

ES-10 replaces finding an answer here. Making its audio and inserting it stay the same.
"""

import json
import logging
import re
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import Connection, text

from api.database import engine
from api.playback.model import Segment, Sentence
from api.playback.operations import AnchorNotFoundError, Answer, ParentNotFoundError
from api.playback.playlist import read_segments
from api.playback.questions import insert_answer, move
from api.speech.audio_jobs import queue_voices
from api.speech.contract import SpeechError, UnavailableError
from api.speech.renders import render
from api.speech.say import CannotSayError
from api.speech.say import say as speak
from api.speech.settings import settings
from api.storage import store
from workers.queue import Commit, add_job

# Longer than a player waits before it carries on without the answer (ES-01 section 4). The job is
# put off, so that it does not keep a worker from other listeners.
SLOW_SECONDS = 10.0
NO_ANSWER = "no_prepared_answer"
# Rule 13: a long question is paraphrased to the prepared host line.
LONG_WORDS = 24
NAME = re.compile(r"\b[A-Z][a-z]{2,}\b")

log = logging.getLogger(__name__)


def plain(question: str) -> str:
    """So that capitals, punctuation and spacing do not matter."""
    return " ".join(re.sub(r"[^\w%]+", " ", question.casefold()).split())


def find_answer(sample: dict[str, Any], question: str) -> dict[str, Any] | None:
    """Only a wording on the list counts. A near match could answer the wrong question."""
    wanted = plain(question)
    for answer in sample.get("answers", []):
        if wanted in (plain(ask) for ask in answer["asks"]):
            return answer
    return None


def queue_answer(connection: Connection, question: UUID, key: str, delay: float = 0) -> None:
    payload = {"question_id": str(question), "waited": delay > 0}
    add_job(connection, "live", "answer", payload, key=key, delay=delay)


def _own_copy(question: UUID, templates: list[Segment]) -> list[Segment]:
    """Each question gets its own segment versions, so a position never means two places."""
    return [
        Segment(uuid5(question, str(n)), s.speaker_id, s.origin, s.sentences)
        for n, s in enumerate(templates)
    ]


def host_says(text: str, asks: list[str]) -> str | None:
    """The question as a host says it (ES-01 rule 13, PLY-022). None if it cannot be spoken."""
    canonical = asks[0]
    spoken = canonical
    words = text.split()
    named = any(
        token not in canonical and token not in {"What", "Who", "How", "Why", "I"}
        for token in NAME.findall(text)
    )
    misspelled = "standrd" in plain(text)
    if (
        len(words) <= LONG_WORDS
        and not named
        and not misspelled
        and any(plain(text) == plain(ask) for ask in asks)
    ):
        spoken = next(ask for ask in asks if plain(text) == plain(ask))
    try:
        speak(tuple(spoken.split()), settings().pronunciations)
    except CannotSayError:
        return None
    return spoken


def _say_the_question(
    question: UUID, own: list[Segment], text: str, asks: list[str]
) -> list[Segment]:
    """Opening line, then the question as a host says it, unless that line cannot be spoken."""
    acknowledgements = [segment for segment in own if segment.origin == "acknowledgement"]
    rest = [segment for segment in own if segment.origin != "acknowledgement"]
    opening = acknowledgements[0]
    spoken = host_says(text, asks)
    if not spoken:
        return [opening, *rest]
    said = Segment(
        uuid5(question, "spoken-question"),
        opening.speaker_id,
        "acknowledgement",
        (Sentence("s1", tuple(spoken.split())),),
    )
    return [opening, said, *rest]


def save_segments(connection: Connection, segments: list[Segment], number: int = 1) -> None:
    connection.execute(
        text("""
            insert into segment_version (id, segment_id, number, speaker_id, origin, sentences)
            values (:id, :id, :number, :speaker, :origin, :sentences) on conflict do nothing
        """),
        [
            {
                "id": segment.id,
                "number": number,
                "speaker": segment.speaker_id,
                "origin": segment.origin,
                "sentences": json.dumps([_row(sentence) for sentence in segment.sentences]),
            }
            for segment in segments
        ],
    )


def _row(sentence: Sentence) -> dict[str, Any]:
    return {
        "id": sentence.id,
        "words": list(sentence.words),
        "citations": list(sentence.citations),
    }


def _make_audio(segments: list[Segment], voices: dict[str, str]) -> None:
    for segment in segments:
        for last_try in (False, True):
            try:
                render(engine(), store(), segment, voices[segment.speaker_id])
                break
            except UnavailableError:
                if last_try:
                    raise


def answer(payload: dict[str, Any]) -> Commit:
    """The live job. Its commit inserts the answer, in the same transaction as "job done"."""
    question = UUID(payload["question_id"])
    with engine().begin() as connection:
        # Not from "failed". Only the listener can ask to try again.
        move(connection, question, "preparing", only_from="captured")
        row = connection.execute(
            text("""
                select q.state, q.text, q.parent_question_id, q.branch_id, b.voices, v.sample
                from question q join branch b on b.id = q.branch_id
                join episode_version v on v.id = b.episode_version_id where q.id = :id
            """),
            {"id": question},
        ).one()
        found = find_answer(row.sample, row.text or "") if row.state == "preparing" else None
        templates = read_segments(connection, [UUID(key) for key in (found or {}).get("lines", [])])
        lines = [s for s in templates if not (row.parent_question_id and s.origin == "bridge")]
        own = _own_copy(question, lines)
        if found:
            own = _say_the_question(question, own, row.text or "", found["asks"])
        if found and found["kind"] in ("answered", "slow", "not_covered"):
            save_segments(connection, own)

    if row.state != "preparing":
        return lambda _: None
    if found is None:
        return lambda c: _finish(c, question, "not_covered", {"reason": NO_ANSWER})
    spoken = [line for line in templates if line.origin == "answer"]
    said = " ".join(" ".join(s.words) for line in spoken for s in line.sentences)
    match found["kind"]:
        case "failed":
            return lambda c: _finish(c, question, "failed", {})
        case "text_only":
            return lambda c: _finish(c, question, "text_only", {"text": said})
        case "not_covered":
            try:
                _make_audio(own, row.voices)
            except SpeechError as error:
                log.warning("Question %s has no audio: %s", question, type(error).__name__)
            result = {
                "reason": "not_in_documents",
                "text": said,
                "lines": [str(segment.id) for segment in own],
            }
            return lambda c: _finish(c, question, "not_covered", result)
        case "slow" if not payload.get("waited"):
            key = f"answer:{question}:slow"
            return lambda c: queue_answer(c, question, key, delay=SLOW_SECONDS)
        case _:
            pass
    try:
        _make_audio(own, row.voices)
    except SpeechError as error:
        # Rule 13: if the host cannot say the question, keep the opening line alone.
        opening = [s for s in own if s.origin == "acknowledgement"][:1]
        rest = [s for s in own if s.origin != "acknowledgement"]
        quieter = [*opening, *rest]
        if quieter != own:
            try:
                with engine().begin() as connection:
                    save_segments(connection, quieter)
                _make_audio(quieter, row.voices)
                own = quieter
            except SpeechError:
                log.warning("Question %s has no audio: %s", question, type(error).__name__)
                return lambda c: _finish(c, question, "text_only", {"text": said})
        else:
            log.warning("Question %s has no audio: %s", question, type(error).__name__)
            return lambda c: _finish(c, question, "text_only", {"text": said})

    parts = Answer(
        tuple(s for s in own if s.origin == "acknowledgement"),
        tuple(s for s in own if s.origin == "answer"),
        next((s for s in own if s.origin == "bridge"), None),
    )

    def commit(connection: Connection) -> None:
        try:
            insert_answer(connection, question, parts)
        except (AnchorNotFoundError, ParentNotFoundError):
            # The answer it was asked in has been removed, so there is nowhere to put this.
            _finish(connection, question, "failed", {})
            return
        # The listener may have chosen other voices while this answer was being made.
        branch = {"id": row.branch_id}
        now = connection.execute(
            text("select voices, version from branch where id = :id"), branch
        ).one()
        if now.voices != row.voices:
            queue_voices(connection, row.branch_id, now.version)

    return commit


def _finish(connection: Connection, question: UUID, state: Any, result: dict[str, Any]) -> None:
    move(connection, question, state, result)
