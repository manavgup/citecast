"""Reads the claims in a document, each with its exact quote and conditions (ES-05 section 3).

Claims are read once for each document version and model, in batches, as background jobs.
"""

import json
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal, get_args
from uuid import UUID, uuid4

from pydantic import BaseModel, field_validator
from sqlalchemy import Connection, text

from api.database import engine
from api.documents.passages import SENTENCE_END
from api.models.ask import ask
from api.models.fake import REPLIES
from api.models.settings import model
from api.writing.facts import numbers
from api.writing.quotes import locate
from workers.queue import Commit, add_job, key_after_failures

# Change it whenever the rules below change, so that claims are read again.
RULES_VERSION = "1"
BATCH_WORDS = 1500
MISQUOTED = 0.2
Kind = Literal["concept", "step", "technical_detail", "outcome", "number", "decision", "obligation"]
RULES = """
Find the claims in these passages from one document. A claim is one statement that a listener
should learn, and that can stand alone.

For each claim give:
- passage: the ID of the passage it comes from.
- quote: the exact words in that passage that state it, copied letter for letter. Do not shorten
  them, correct them or join separate parts.
- statement: the claim in one plain sentence. Add nothing that the quote does not say. Keep every
  number, name and date as it is.
- kind: concept, step, technical_detail, outcome, number, decision or obligation.
- must_keep: true for an obligation, a warning, a limit or a deadline.
- conditions: every condition and exception that belongs to the claim, such as "unless it is
  pre-approved". Each has text, and quote, its exact words in the same passage.

Skip titles, page furniture and text that states nothing. Do not repeat a claim. Use only the
passages. Do not add anything that you know from elsewhere.
"""
EXCEPTION = re.compile(
    r"\b(unless|except|excluding|only if|only when|provided that|other than|until)\b", re.I
)
MORE = re.compile(r"(however|except|this does not apply|unless)\b", re.I)
MUST = re.compile(
    r"\b(must|shall|required|may not|never|do not|prohibited|at most|at least|no later than"
    r"|warning)\b",
    re.I,
)
# Called in the commit of the last batch, with the document version whose claims are now complete.
WHEN_READ: list[Callable[[Connection, UUID], None]] = []


@dataclass(frozen=True)
class Condition:
    text: str
    quote_id: UUID


@dataclass(frozen=True)
class Claim:
    id: UUID
    document_version_id: UUID
    document: str
    passage_id: UUID
    passage: str  # the whole text of the passage
    passage_kind: Literal["text", "table", "notes"]
    document_kind: str  # "pdf" and so on
    heading: str | None
    page: int | None
    statement: str
    quote_id: UUID
    quote: str
    kind: Kind
    must_keep: bool
    conditions: tuple[Condition, ...]


# --- what the model replies


class ConditionReply(BaseModel):
    text: str
    quote: str = ""


class ClaimReply(BaseModel):
    passage: str
    quote: str
    statement: str
    kind: Kind = "concept"
    must_keep: bool = False
    conditions: list[ConditionReply] = []

    @field_validator("kind", mode="before")
    @classmethod
    def _known(cls, value: object) -> object:
        """A kind that we do not know loses nothing but its rank."""
        name = str(value).strip().lower().replace(" ", "_")
        return name if name in get_args(Kind) else "concept"


class ClaimsReply(BaseModel):
    claims: list[ClaimReply]


# --- rules in code. They only add safety


Range = tuple[int, int]


@dataclass(frozen=True)
class Found:
    """A claim whose quote is in the text. The ranges are places in the passage."""

    passage: UUID
    quote: Range
    statement: str
    kind: Kind
    must_keep: bool
    conditions: tuple[tuple[str, Range], ...]


def confirm(reply: ClaimReply, passage: UUID, words: str) -> Found | None:
    """The claim with exact places and every condition. None if its quote is not in the text."""
    quote = locate(reply.quote, words)
    statement = " ".join(reply.statement.replace("\0", " ").split())
    if quote is None or not statement:
        return None
    conditions: list[tuple[str, Range]] = []
    for one in reply.conditions:
        if said := " ".join(one.text.replace("\0", " ").split()):
            # A condition is never lost, even if the model did not quote it exactly.
            place = locate(one.quote, words) or locate(one.text, words) or quote
            conditions.append((said, place))
    for first, past in _missed(words, quote):
        if not any(a < past and first < b for _, (a, b) in conditions if (a, b) != quote):
            conditions.append((" ".join(words[first:past].split()).rstrip(",.!?;:"), (first, past)))
    exact = words[slice(*quote)]
    limit = MUST.search(exact) or (re.search(r"\bwithin\b", exact, re.I) and numbers(exact))
    must_keep = reply.must_keep or reply.kind == "obligation" or bool(limit)
    return Found(passage, quote, statement, reply.kind, must_keep, tuple(conditions))


def _sentences(words: str) -> Iterator[Range]:
    first = 0
    for end in re.finditer(rf"{SENTENCE_END.pattern}|\n", words):
        yield first, end.start()
        first = end.end()
    yield first, len(words)


def _missed(words: str, quote: Range) -> Iterator[Range]:
    """Exceptions in the sentences that the quote touches, and in the one that follows."""
    sentences = list(_sentences(words))
    touched = [n for n, (a, b) in enumerate(sentences) if a < quote[1] and quote[0] < b]
    for number in touched:
        first, past = sentences[number]
        if found := EXCEPTION.search(words[first:past]):
            start = first + found.start()
            # "Unless it is urgent, two people review it": the exception stands before the quote.
            yield (start, quote[0]) if start < quote[0] else (start, past)
    after = touched[-1] + 1 if touched else len(sentences)
    if after < len(sentences) and MORE.match(words[slice(*sentences[after])]):
        yield sentences[after]


# --- jobs


def _made_by() -> str:
    about = model().about()
    return f"{about.provider}:{about.model}:{RULES_VERSION}"


def queue_claims(connection: Connection, version: UUID) -> bool:
    """Starts reading the claims of a document version. True if they have all been read already.

    Safe to call again: it goes on with batches that failed, and repeats nothing.
    """
    key = {"version": version, "made_by": _made_by()}
    batches = _batches(connection, version)
    connection.execute(
        text("""
            insert into extraction (id, document_version_id, made_by, waiting)
            values (:id, :version, :made_by, :waiting) on conflict do nothing
        """),
        key | {"id": uuid4(), "waiting": len(batches)},
    )
    query = """
        select id, waiting from extraction
        where document_version_id = :version and made_by = :made_by for update
    """
    row = connection.execute(text(query), key).one()
    if row.waiting == 0:
        return True
    for number, (first, last) in enumerate(batches):
        payload = {"extraction_id": str(row.id), "first": first, "last": last}
        name = key_after_failures(connection, f"claims:{row.id}:{number}")
        add_job(connection, "background", "extract_claims", payload, key=name)
    return False


def _batches(connection: Connection, version: UUID) -> list[Range]:
    """The first and last position of each batch. The text never changes, so neither do these."""
    query = """
        select position, words from passage
        where document_version_id = :id and left_out is null order by position
    """
    batches: list[Range] = []
    size = BATCH_WORDS
    for row in connection.execute(text(query), {"id": version}):
        if size + row.words > BATCH_WORDS:
            batches.append((row.position, row.position))
            size = 0
        batches[-1] = (batches[-1][0], row.position)
        size += row.words
    return batches


def all_read(connection: Connection, versions: Sequence[UUID]) -> bool:
    """Not if one of them has only just been added, and nobody has started to read it."""
    query = """
        select count(*) from extraction
        where document_version_id = any(:versions) and made_by = :made_by and waiting = 0
    """
    values = {"versions": list(versions), "made_by": _made_by()}
    return connection.execute(text(query), values).scalar_one() == len(set(versions))


def progress(connection: Connection, versions: Sequence[UUID]) -> tuple[int, int]:
    """Batches done and batches in all, for "Reading your documents: 4 of 12 parts"."""
    query = """
        select id, waiting from extraction
        where document_version_id = any(:versions) and made_by = :made_by
    """
    rows = connection.execute(text(query), {"versions": list(versions), "made_by": _made_by()})
    waiting = {row.id: row.waiting for row in rows}
    count = "select count(distinct payload ->> 'first') from job where key like :key"
    whole = sum(
        connection.execute(text(count), {"key": f"claims:{key}:%"}).scalar_one() for key in waiting
    )
    return whole - sum(waiting.values()), whole


def extract_claims(payload: dict[str, Any]) -> Commit:
    """The background job for one batch of passages."""
    extraction = UUID(payload["extraction_id"])
    key = {"id": extraction, "first": payload["first"], "last": payload["last"]}
    with engine().connect() as connection:
        rows = connection.execute(
            text("""
                select p.id, p.position, p.heading, p.text, d.name from extraction e
                join passage p on p.document_version_id = e.document_version_id
                join document_version v on v.id = e.document_version_id
                join document d on d.id = v.document_id
                where e.id = :id and p.position between :first and :last and p.left_out is null
                order by p.position
            """),
            key,
        ).all()
    if not rows:
        return lambda _: None  # the document was deleted
    passages = {f"p{number}": row for number, row in enumerate(rows, 1)}
    data = {
        "document": rows[0].name,
        "passages": [
            {"id": name, "heading": row.heading, "text": row.text} for name, row in passages.items()
        ],
    }
    found: dict[tuple[UUID, Range, str], Found] = {}
    dropped = 0
    for reply in ask("claims", RULES, data, ClaimsReply).claims:
        row = passages.get(reply.passage)
        claim = confirm(reply, row.id, row.text) if row else None
        if claim is None:
            dropped += 1
        else:
            found.setdefault((claim.passage, claim.quote, claim.statement), claim)
    places = {row.id: row.position for row in rows}
    ordered = sorted(found.values(), key=lambda one: (places[one.passage], one.quote))

    def commit(connection: Connection) -> None:
        version = connection.execute(
            text("""
                update extraction set waiting = waiting - 1, dropped = dropped + :dropped
                where id = :id returning document_version_id, waiting
            """),
            {"id": extraction, "dropped": dropped},
        ).one_or_none()
        if version is None:
            return
        for number, claim in enumerate(ordered):
            _save(connection, extraction, payload["first"] * 1000 + number, claim)
        if version.waiting == 0:
            for tell in WHEN_READ:
                tell(connection, version.document_version_id)

    return commit


def save_quote(connection: Connection, passage: UUID, place: Range) -> UUID:
    """The ID of this exact range. The same range always has the same one."""
    key = {"id": uuid4(), "passage": passage, "first": place[0], "past": place[1]}
    connection.execute(
        text("""
            insert into quote (id, passage_id, first, past) values (:id, :passage, :first, :past)
            on conflict do nothing
        """),
        key,
    )
    query = "select id from quote where passage_id = :passage and first = :first and past = :past"
    return connection.execute(text(query), key).scalar_one()


def _save(connection: Connection, extraction: UUID, position: int, claim: Found) -> None:
    conditions = [
        {"text": said, "quote_id": str(save_quote(connection, claim.passage, place))}
        for said, place in claim.conditions
    ]
    connection.execute(
        text("""
            insert into claim (id, extraction_id, position, statement, quote_id, kind, must_keep,
              conditions)
            values (:id, :extraction, :position, :statement, :quote, :kind, :must_keep,
              :conditions)
        """),
        {
            "id": uuid4(),
            "extraction": extraction,
            "position": position,
            "statement": claim.statement,
            "quote": save_quote(connection, claim.passage, claim.quote),
            "kind": claim.kind,
            "must_keep": claim.must_keep,
            "conditions": json.dumps(conditions),
        },
    )


# --- reading them back


def read_claims(
    connection: Connection, versions: Sequence[UUID], planned: UUID | None = None
) -> list[Claim]:
    """The claims that the present model found, in reading order. The caller checks the rights.

    With `planned`, those in the plan of this episode version, whichever model found them.
    """
    rows = connection.execute(
        text("""
            select c.id, e.document_version_id, d.name as document, p.id as passage_id,
              p.text as passage, p.kind as passage_kind, v.kind as document_kind, p.heading,
              p.page, c.statement, c.quote_id, q.first, q.past, c.kind, c.must_keep, c.conditions
            from claim c join extraction e on e.id = c.extraction_id
            join quote q on q.id = c.quote_id join passage p on p.id = q.passage_id
            join document_version v on v.id = e.document_version_id
            join document d on d.id = v.document_id
            where e.document_version_id = any(:versions) and case
              when cast(:planned as uuid) is null then e.made_by = :made_by
              else exists (select 1 from planned_claim l where l.claim_id = c.id
                             and l.episode_version_id = :planned) end
            order by array_position(:versions, e.document_version_id), c.position
        """),
        {
            "versions": list(versions),
            "made_by": None if planned else _made_by(),
            "planned": planned,
        },
    ).mappings()
    claims: list[Claim] = []
    for row in rows:
        fields: dict[str, Any] = dict(row)
        first, past, conditions = (fields.pop(name) for name in ("first", "past", "conditions"))
        fields["quote"] = fields["passage"][first:past]
        fields["conditions"] = tuple(
            Condition(one["text"], UUID(one["quote_id"])) for one in conditions
        )
        claims.append(Claim(**fields))
    return claims


def misquoted(connection: Connection, version: UUID) -> bool:
    """More than one in five claims was thrown away, because its quote was not in the text."""
    query = """
        select coalesce(sum(e.dropped), 0) as dropped, (select count(*) from claim c
          join extraction x on x.id = c.extraction_id
          where x.document_version_id = :id and x.made_by = :made_by) as kept
        from extraction e where e.document_version_id = :id and e.made_by = :made_by
    """
    row = connection.execute(text(query), {"id": version, "made_by": _made_by()}).one()
    return row.dropped > MISQUOTED * (row.dropped + row.kept)


# --- the fake model


def _fake(data: dict[str, Any]) -> dict[str, Any]:
    """Every sentence of a passage is a claim, in its own words."""
    claims: list[dict[str, Any]] = []
    for passage in data["passages"]:
        words = passage["text"]
        for first, past in _sentences(words):
            quote = words[first:past]
            if len(quote.split()) < 4 or MORE.match(quote):
                continue
            kind = "obligation" if MUST.search(quote) else "number" if numbers(quote) else "concept"
            claims.append(
                {
                    "passage": passage["id"],
                    "quote": quote,
                    "statement": " ".join(quote.split()),
                    "kind": kind,
                }
            )
    return {"claims": claims}


REPLIES["claims"] = _fake
