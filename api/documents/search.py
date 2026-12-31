"""Finds passages by keyword, and by meaning if a search model is set (ES-04 section 7)."""

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Connection, text

from api.models.contract import EmbeddingModel, ModelError, NoModelError
from api.models.settings import embedding_model
from workers.queue import add_job

BATCH = 100
SECONDS = 5  # a listener is waiting
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Found:
    id: UUID
    document_version_id: UUID
    document: str
    page: int | None
    heading: str | None
    kind: str
    text: str
    score: float


def find(connection: Connection, versions: Sequence[UUID], words: str, most: int) -> list[Found]:
    """The best passages first, only from these document versions. The caller checks the rights."""
    scores: dict[UUID, float] = {}
    for ranked in (_by_word(connection, versions, words), _by_meaning(connection, versions, words)):
        for rank, passage in enumerate(ranked, 1):
            scores[passage] = scores.get(passage, 0) + 1 / (60 + rank)
    best = sorted(scores, key=lambda key: -scores[key])[:most]
    rows = connection.execute(
        text("""
            select p.id, p.document_version_id, d.name as document, p.page, p.heading, p.kind,
              p.text
            from passage p join document_version v on v.id = p.document_version_id
            join document d on d.id = v.document_id where p.id = any(:ids)
        """),
        {"ids": best},
    ).mappings()
    found = {row["id"]: Found(**row, score=scores[row["id"]]) for row in rows}
    return [found[key] for key in best]


def _by_word(connection: Connection, versions: Sequence[UUID], words: str) -> list[UUID]:
    """Any word of the question may match. A word that few passages have counts for more."""
    query = """
        with wanted as (
          select unnest(tsvector_to_array(to_tsvector('english', :words))) as word
        ), usable as (
          select id, position, document_version_id, search from passage
          where document_version_id = any(:versions) and left_out is null
        ), hits as (
          select u.id, u.position, w.word, ts_rank(u.search, plain.query) as rank
          from usable u cross join wanted w
          cross join lateral (select (quote_literal(w.word))::tsquery as query) plain
          where u.search @@ plain.query
        ), weights as (
          select word, ln(1 + (select count(*) from usable)::float / count(*)) as weight
          from hits group by word
        )
        select id from hits join weights using (word)
        group by id, position order by sum(weight * (1 + rank)) desc, position, id limit 100
    """
    return list(
        connection.execute(text(query), {"words": words, "versions": list(versions)}).scalars()
    )


def _by_meaning(connection: Connection, versions: Sequence[UUID], words: str) -> list[UUID]:
    try:
        model = embedding_model()
        # Before the question is sent: is there anything to compare it with?
        rows = connection.execute(
            text("""
                select id, embedding from passage
                where document_version_id = any(:versions) and left_out is null
                  and embedded_by = :model
            """),
            {"versions": list(versions), "model": model_name(model)},
        ).all()
        if not rows:
            return []
        wanted = model.embed([words], SECONDS)[0]
    except NoModelError:
        return []
    except ModelError as error:
        log.warning("Search by meaning did not work, so words only: %s", type(error).__name__)
        return []
    close = {row.id: _alike(wanted, row.embedding) for row in rows if row.embedding}
    return sorted(close, key=lambda key: -close[key])[:100]


def _alike(one: list[float], other: list[float]) -> float:
    if len(one) != len(other):
        return -1
    return math.sumprod(one, other) / ((math.hypot(*one) * math.hypot(*other)) or 1)


def model_name(model: EmbeddingModel) -> str:
    """Kept beside the numbers, because numbers from two models cannot be compared."""
    about = model.about()
    return f"{about.provider}:{about.model}"


def queue_embeddings(connection: Connection, version: UUID) -> None:
    """Does nothing without a search model, or when it was done before."""
    try:
        name = model_name(embedding_model())
    except NoModelError:
        return
    query = "select max(position) from passage where document_version_id = :id"
    last = connection.execute(text(query), {"id": version}).scalar_one()
    for first in range(0, (last if last is not None else -1) + 1, BATCH):
        payload = {"version_id": str(version), "first": first}
        key = f"embed:{version}:{first}:{name}"
        add_job(connection, "background", "embed_passages", payload, key=key)
