"""Decides what the documents cover, and writes an answer that passes every check.

ES-10 sections 5 and 6. The checks are those of the script.
"""

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from api.documents.passages import SENTENCE_END
from api.models.ask import ask
from api.models.contract import UnreachableError
from api.models.fake import REPLIES
from api.questions.aloud import only_uses
from api.questions.evidence import Evidence, Later
from api.writing import prompts
from api.writing.checks import (
    MEANING,
    Condition,
    Problem,
    Sentence,
    Source,
    check_line,
    content,
)
from api.writing.quotes import locate

LONGEST, SHORT = 90, 40  # words
FEWEST_QUOTED = 3
ONE_CALL = 15.0
ALL_CALLS = 35.0  # from the start, so that there is time left to speak

Reason = Literal["not_in_documents", "not_supported"]


class Timer:
    """What is left for the model. A listener is waiting."""

    def __init__(self, seconds: float = ALL_CALLS) -> None:
        self._end = time.monotonic() + seconds

    def left(self) -> float:
        rest = self._end - time.monotonic()
        if rest < 1:
            raise UnreachableError("The model took too long for a live question.")
        return min(ONE_CALL, rest)


class SentenceReply(BaseModel):
    text: str
    passage: str | None = None
    quote: str | None = None


class AnswerReply(BaseModel):
    covered: Literal["yes", "partly", "no"]
    sentences: list[SentenceReply] = []
    missing: str | None = None


class RepairReply(BaseModel):
    sentences: list[SentenceReply]


@dataclass(frozen=True)
class Written:
    """A checked sentence. The quote is a range in the passage. None: it only connects."""

    text: str
    passage: UUID | None
    first: int = 0
    past: int = 0
    claims: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class Answer:
    sentences: tuple[Written, ...]
    partly: bool
    missing: str
    later: Later | None
    dropped: bool = False  # something was written, but the documents did not support it


def write(evidence: Evidence, timer: Timer, checking: Any = lambda: None) -> Answer | Reason:
    """Raises the model's error if there is no answer in time. Nothing is saved here."""
    if not evidence.passages:
        return "not_in_documents"
    short = evidence.later is not None
    reply = ask("answer", prompts.ANSWER, _data(evidence, short), AnswerReply, timer.left())
    sentences = _trim(reply.sentences, short)
    if reply.covered == "no" or not sentences:
        return "not_in_documents"
    checking()
    kept, dropped = _settle(evidence, sentences, short, timer)
    if not any(one.passage for one in kept):
        return "not_supported"
    # The listener is told, also if the model said that everything was covered (ASK-007).
    partly = reply.covered == "partly" or dropped
    missing = " ".join((reply.missing or "").split())
    later = evidence.later
    return Answer(
        kept,
        partly,
        # On screen only. The model may repeat the listener's words here, and nothing else.
        missing if partly and only_uses(missing, evidence.question) else "",
        later if later and later.passage in {one.passage for one in kept} else None,
        dropped and reply.covered != "partly",
    )


def _data(evidence: Evidence, short: bool) -> dict[str, Any]:
    before = evidence.before
    return {
        "question": evidence.question,
        "recent": evidence.recent,
        "before": {"question": before.question, "answer": before.answer} if before else None,
        "vocabulary": evidence.persona,
        "short": short,
        "passages": [
            {
                "id": name,
                "document": one.document,
                "heading": one.heading,
                "text": one.text,
                "claims": [
                    {"text": claim.statement, "conditions": [c.text for c in claim.conditions]}
                    for claim in one.claims
                ],
            }
            for name, one in evidence.passages.items()
        ],
    }


def _trim(sentences: Sequence[SentenceReply], short: bool) -> list[SentenceReply]:
    """Whole sentences go from the end. The first one always stays."""
    most, count, kept = SHORT if short else LONGEST, 0, list[SentenceReply]()
    for one in sentences:
        words = " ".join(one.text.split())
        count += len(words.split())
        if kept and count > most:
            break
        if words:
            kept.append(one.model_copy(update={"text": words}))
    return kept


def _settle(
    evidence: Evidence, sentences: list[SentenceReply], short: bool, timer: Timer
) -> tuple[tuple[Written, ...], bool]:
    """Checks, repairs once, drops what fails again, and checks what is left. Empty: nothing is.

    Also whether a sentence with a source was dropped.
    """
    problems, written = _check(evidence, sentences, timer)
    if not problems:
        return written, False
    sentences = _trim(_repair(evidence, sentences, problems, timer), short)
    problems, written = _check(evidence, sentences, timer)
    if not problems:
        return written, False
    failed = {problem.sentence for problem in problems}
    rest = [one for number, one in enumerate(sentences) if number not in failed]
    # Again, because a sentence that is gone could have held a condition of another.
    problems, written = _check(evidence, rest, timer)
    dropped = any(sentences[number].passage for number in failed)
    return (() if problems else written), dropped


def _check(
    evidence: Evidence, sentences: Sequence[SentenceReply], timer: Timer
) -> tuple[Sequence[Problem], tuple[Written, ...]]:
    if not sentences:
        return (), ()
    line: list[Sentence] = []
    sources: dict[str, Source] = {}
    written: list[Written] = []
    for number, one in enumerate(sentences):
        if not one.passage and not one.quote:
            line.append(Sentence(one.text))
            written.append(Written(one.text, None))
            continue
        # A quote that is not there leaves the source out, and then the check refuses the sentence.
        name = f"s{number}"
        line.append(Sentence(one.text, (name,)))
        passage = evidence.passages.get(one.passage or "")
        quote = one.quote or ""
        place = locate(quote, passage.text) if passage else None
        if passage is None or place is None or len(quote.split()) < FEWEST_QUOTED:
            continue
        first, past = place
        claims = [
            claim
            for claim in passage.claims
            if (at := locate(claim.quote, passage.text)) and at[0] < past and first < at[1]
        ]
        conditions = [Condition(c.text, a.must_keep) for a in claims for c in a.conditions]
        sources[name] = Source(
            passage=passage.text,
            document=passage.document,
            quote=passage.text[first:past],
            pdf_table=passage.pdf_table,
            conditions=tuple(dict.fromkeys(conditions)),
        )
        ids = tuple(claim.id for claim in claims)
        written.append(Written(one.text, passage.id, first, past, ids))
    known, say = evidence.names, evidence.pronunciations
    checked = check_line(line, sources, known, say, timer.left())
    # In a script a person reads these warnings. Nobody does here, so they count as problems.
    refused = [one for one in checked.warnings if one.code in ("negative", "not_needed")]
    return [*checked.problems, *refused], tuple(written)


def _repair(
    evidence: Evidence,
    sentences: Sequence[SentenceReply],
    problems: Sequence[Problem],
    timer: Timer,
) -> list[SentenceReply]:
    data = {
        "question": evidence.question,
        "sentences": [one.model_dump() for one in sentences],
        "problems": [
            {
                "sentence": sentences[p.sentence].text,
                "problem": MEANING.get(p.code, p.code),
                "detail": p.detail,
            }
            for p in problems
        ],
        "passages": _data(evidence, False)["passages"],
    }
    rules = prompts.REPAIR_ANSWER
    return ask("repair_answer", rules, data, RepairReply, timer.left()).sentences


# --- the fake model


def _parts(passage: dict[str, Any]) -> list[str]:
    return [
        " ".join(part.split())
        for part in re.split(rf"{SENTENCE_END.pattern}|\n", passage["text"])
        if len(part.split()) >= FEWEST_QUOTED
    ]


def _fake(data: dict[str, Any]) -> dict[str, Any]:
    """Reads out the sentences that share the most words with the question."""

    def best(words: set[str]) -> list[tuple[int, dict[str, Any]]]:
        found = [
            (len(words & content(part)), {"text": part, "passage": one["id"], "quote": part})
            for one in data["passages"]
            for part in _parts(one)
        ]
        return sorted(found, key=lambda pair: -pair[0])

    wanted = content(data["question"])
    if len(wanted) < 2:
        # It points at what was just said, or at the answer before it.
        said = data["before"]["answer"] if data["before"] else data["recent"][-200:]
        found = best(wanted | content(said))
        return {"covered": "yes" if found else "no", "sentences": [one for _, one in found[:1]]}
    asked = re.split(r"(?:, | )and (?=how|what|who|when|where|why|which)", data["question"])
    answers = [(part, best(content(part))) for part in asked]
    covered = [
        found[0][1]
        for part, found in answers
        if found and found[0][0] >= max(1, len(content(part)) * 0.6)
    ]
    missing = [
        part
        for part, found in answers
        if not found or found[0][0] < max(1, len(content(part)) * 0.6)
    ]
    if not covered:
        return {"covered": "no", "sentences": [], "missing": data["question"]}
    return {
        "covered": "partly" if missing else "yes",
        "sentences": covered,
        "missing": " and ".join(missing),
    }


def _fake_repair(data: dict[str, Any]) -> dict[str, Any]:
    """Reads each quote's whole sentence, and the conditions that belong to it."""
    result: list[dict[str, Any]] = []
    texts = {one["id"]: one for one in data["passages"]}
    for sentence in data["sentences"]:
        passage = texts.get(sentence["passage"])
        if passage is None:
            continue
        wanted = [sentence["quote"] or ""]
        for claim in passage["claims"]:
            if locate(wanted[0], claim["text"]) or locate(claim["text"], wanted[0]):
                wanted += claim["conditions"]
        for part in _parts(passage):
            row = {"text": part, "passage": sentence["passage"], "quote": part}
            if any(locate(words, part) for words in wanted) and row not in result:
                result.append(row)
    return {"sentences": result}


REPLIES["answer"] = _fake
REPLIES["repair_answer"] = _fake_repair
