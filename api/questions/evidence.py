"""Finds what the documents say about a question (ES-10 section 4).

This is code. The model is asked for other search words only when the listener's own find nothing.
"""

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Connection, text

from api.database import engine
from api.documents.search import find
from api.models.ask import ask
from api.models.fake import REPLIES
from api.playback import positions
from api.playback.branches import read_playlist
from api.playback.model import Item, Playlist, Position, Sentence
from api.playback.operations import AnchorNotFoundError, ParentNotFoundError
from api.speech.renders import respelled
from api.speech.settings import settings
from api.writing import making, prompts
from api.writing.choices import choices
from api.writing.claims import Claim, read_claims
from api.writing.facts import known_names, words_of
from api.writing.limits import SPOKEN_WORDS

RECENT_WORDS = 2 * SPOKEN_WORDS  # about two minutes
NEAR, MOST = 3, 8
OTHER_WORDS = 8
POINTING = frozenset("that this it these those they them".split())


@dataclass(frozen=True)
class Passage:
    id: UUID
    document: str
    heading: str | None
    text: str
    pdf_table: bool
    claims: tuple[Claim, ...]


@dataclass(frozen=True)
class Later:
    """The first line of the script, after this place, that is about the best passage."""

    passage: UUID
    segment_version_id: UUID
    sentence_id: str
    chapter: int


@dataclass(frozen=True)
class Before:
    """The question that this one follows."""

    question: str
    answer: str


@dataclass(frozen=True)
class Evidence:
    question: str
    recent: str
    before: Before | None
    passages: dict[str, Passage]  # by a short name for the model
    later: Later | None
    chapter: int  # where it was asked
    persona: str
    names: frozenset[str]  # proper names in the documents
    words: frozenset[str]  # every word in the documents
    pronunciations: dict[str, str]


class OtherWords(BaseModel):
    words: list[str]


type Spoken = tuple[Item, Sentence]


def gather(row: Any, seconds: float) -> Evidence:
    """`row` is the question. With no passages, nothing was found."""
    with engine().connect() as connection:
        versions = making.documents_of(connection, row.episode_version_id)
        playlist = read_playlist(connection, row.branch_id)
        heard, ahead = _around(playlist, row)
        before = _before(connection, playlist, row.parent_question_id)
        recent = _recent(heard)
        points = _points(connection, versions, row.text)
        wanted = row.text
        if before:
            wanted += f" {before.question} {before.answer}"
        if points:
            wanted += f" {_said(recent)}"
        found = [one.id for one in find(connection, versions, wanted, MOST)]
    if not found:
        data = {"question": row.text}
        reply = ask("search_words", prompts.SEARCH_WORDS, data, OtherWords, seconds)
        other = " ".join(reply.words[:OTHER_WORDS])
        with engine().connect() as connection:
            found = [one.id for one in find(connection, versions, other, MOST)]
    with engine().connect() as connection:
        behind = _passages_of(connection, [s for _, s in ahead] + [s for _, s in heard])
        near: list[UUID] = []
        if before:
            answer = [s for i, s in _all(playlist) if i.question_id == row.parent_question_id]
            near += _cited(answer, behind | _passages_of(connection, answer))
        near += _cited(_nearest_first(heard, ahead), behind)
        near = list(dict.fromkeys(near))[:NEAR]
        chosen = list(dict.fromkeys([*near, *found]))[:MOST] if found else []
        best = near[0] if points and near else next(iter(found), None)
        texts = making.passages(connection, versions)
        query = "select persona from making where episode_version_id = :id"
        persona = connection.execute(text(query), {"id": row.episode_version_id}).scalar_one()
        return Evidence(
            question=row.text,
            recent=_said(recent),
            before=before,
            passages=_read(connection, versions, row.episode_version_id, chosen),
            later=_later(best, heard, ahead, behind),
            chapter=heard[-1][0].chapter,
            persona=choices().personas[persona].words,
            names=known_names(texts),
            words=frozenset(word for one in texts for word in words_of(one)),
            pronunciations=settings().pronunciations
            | respelled(connection, row.episode_version_id),
        )


def _all(playlist: Playlist) -> Iterator[Spoken]:
    return ((item, sentence) for item in playlist.items for sentence in item.sentences)


def _around(playlist: Playlist, row: Any) -> tuple[list[Spoken], list[Spoken]]:
    """Up to the sentence it was asked in, and after it, in the listener's own copy."""
    anchor = Position(row.anchor_segment_version_id, row.anchor_sentence_id, row.anchor_word)
    if positions.find(playlist, anchor) is None:
        raise AnchorNotFoundError
    everything = list(_all(playlist))
    here = next(
        n
        for n, (item, sentence) in enumerate(everything)
        if (item.segment.id, sentence.id) == (anchor.segment_version_id, anchor.sentence_id)
    )
    return everything[: here + 1], everything[here + 1 :]


def _said(sentences: Iterable[Spoken]) -> str:
    return " ".join(word for _, sentence in sentences for word in sentence.words)


def _recent(heard: Sequence[Spoken]) -> list[Spoken]:
    """The last two minutes, counted in words."""
    count, first = 0, len(heard)
    while first and count < RECENT_WORDS:
        first -= 1
        count += len(heard[first][1].words)
    return list(heard[first:])


def _nearest_first(heard: Sequence[Spoken], ahead: Sequence[Spoken]) -> list[Sentence]:
    """The sentence being heard, then the rest of its line, then backwards."""
    line = heard[-1][0].segment.id
    rest = [sentence for item, sentence in ahead if item.segment.id == line]
    recent = [(item.segment.id, sentence) for item, sentence in reversed(_recent(heard))]
    mine = [sentence for segment, sentence in recent if segment == line]
    return [*mine, *rest, *(sentence for segment, sentence in recent if segment != line)]


def _before(connection: Connection, playlist: Playlist, parent: UUID | None) -> Before | None:
    if parent is None:
        return None
    said = [(i, s) for i, s in _all(playlist) if i.question_id == parent]
    if not said:
        raise ParentNotFoundError
    asked = connection.execute(text("select text from question where id = :id"), {"id": parent})
    return Before(
        asked.scalar_one(), _said(one for one in said if one[0].segment.origin == "answer")
    )


def _points(connection: Connection, versions: Sequence[UUID], question: str) -> bool:
    """Whether it is about something just heard, such as "What does that mean?" or "Why?"."""
    rows = connection.execute(
        text("""
            select exists (select 1 from passage p where p.document_version_id = any(:versions)
              and p.left_out is null and p.search @@ (quote_literal(word))::tsquery) as known
            from unnest(tsvector_to_array(to_tsvector('english', :words))) as word
        """),
        {"versions": list(versions), "words": question},
    )
    known = list(rows.scalars())
    words = re.findall(r"[^\W_]+", question.casefold())
    if words and words[0] in POINTING:
        return True
    return sum(known) < 2 and (len(known) < 2 or not POINTING.isdisjoint(words))


def _passages_of(connection: Connection, sentences: Iterable[Sentence]) -> dict[str, UUID]:
    """The passage of each quote that is cited."""
    quotes = {UUID(one) for sentence in sentences for one in sentence.citations}
    query = "select id::text, passage_id from quote where id = any(:ids)"
    return {key: one for key, one in connection.execute(text(query), {"ids": list(quotes)})}


def _cited(sentences: Iterable[Sentence], passages: dict[str, UUID]) -> list[UUID]:
    return [passages[c] for s in sentences for c in s.citations if c in passages]


def _later(
    best: UUID | None, heard: list[Spoken], ahead: list[Spoken], passages: dict[str, UUID]
) -> Later | None:
    if best is None or best in _cited((s for _, s in heard), passages):
        return None
    for item, sentence in ahead:
        if item.segment.origin == "script" and best in _cited([sentence], passages):
            return Later(best, item.segment.id, sentence.id, item.chapter)
    return None


def _read(
    connection: Connection, versions: Sequence[UUID], version: UUID, chosen: Sequence[UUID]
) -> dict[str, Passage]:
    """Again only from the pinned versions, with the claims that rest on each passage."""
    rows = connection.execute(
        text("""
            select p.id, d.name as document, p.heading, p.text,
              p.kind = 'table' and v.kind = 'pdf' as pdf_table
            from passage p join document_version v on v.id = p.document_version_id
            join document d on d.id = v.document_id
            where p.id = any(:ids) and v.id = any(:versions) and p.left_out is null
        """),
        {"ids": list(chosen), "versions": list(versions)},
    ).mappings()
    found = {row["id"]: row for row in rows}
    claims = read_claims(connection, versions, planned=version) if found else []
    return {
        f"p{n}": Passage(**found[key], claims=tuple(c for c in claims if c.passage_id == key))
        for n, key in enumerate((key for key in chosen if key in found), 1)
    }


def _fake_words(_: dict[str, Any]) -> dict[str, Any]:
    """Knows no other words."""
    return {"words": []}


REPLIES["search_words"] = _fake_words
