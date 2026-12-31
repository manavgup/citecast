"""The claim ledger: which claims say the same, and which chapter explains each one."""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from api.writing.checks import Condition, Source
from api.writing.claims import Claim, read_claims


@dataclass(frozen=True)
class Idea:
    """A claim that is used, with the others that say the same. Their quotes support it too."""

    claim: Claim
    same: tuple[Claim, ...] = ()
    chapter: int | None = None
    used_in: UUID | None = None

    @property
    def id(self) -> UUID:
        return self.claim.id

    @property
    def all(self) -> tuple[Claim, ...]:
        return (self.claim, *self.same)

    @property
    def must_keep(self) -> bool:
        return any(claim.must_keep for claim in self.all)

    @property
    def quotes(self) -> list[str]:
        """What a sentence that states it cites."""
        conditions = [str(one.quote_id) for claim in self.all for one in claim.conditions]
        return list(dict.fromkeys([*(str(claim.quote_id) for claim in self.all), *conditions]))

    @property
    def source(self) -> Source:
        """For the checks. The passages of claims that say the same are read as one text."""
        first = self.claim
        return Source(
            passage="\n\n".join(dict.fromkeys(claim.passage for claim in self.all)),
            document="; ".join(dict.fromkeys(claim.document for claim in self.all)),
            quote=first.quote,
            pdf_table=any(
                claim.document_kind == "pdf" and claim.passage_kind == "table" for claim in self.all
            ),
            must_keep=self.must_keep,
            conditions=tuple(Condition(one.text, self.must_keep) for one in first.conditions),
        )


def documents(connection: Connection, version: UUID) -> list[Any]:
    query = """
        select e.document_version_id as id, e.wins, d.name, v.number, v.created_at
        from episode_document e join document_version v on v.id = e.document_version_id
        join document d on d.id = v.document_id
        where e.episode_version_id = :id order by d.name, e.document_version_id
    """
    return list(connection.execute(text(query), {"id": version}))


def read_ledger(connection: Connection, version: UUID) -> list[Idea]:
    """In reading order."""
    query = "select * from planned_claim where episode_version_id = :id"
    rows = {row.claim_id: row for row in connection.execute(text(query), {"id": version})}
    versions = [one.id for one in documents(connection, version)]
    found = [claim for claim in read_claims(connection, versions) if claim.id in rows]
    same: dict[UUID, list[Claim]] = {}
    for claim in found:
        if key := rows[claim.id].same_as:
            same.setdefault(key, []).append(claim)
    return [
        Idea(claim, tuple(same.get(claim.id, ())), rows[claim.id].chapter, rows[claim.id].used_in)
        for claim in found
        if rows[claim.id].same_as is None
    ]


def save_plan(
    connection: Connection, version: UUID, ideas: Iterable[Idea], chapter: dict[UUID, int]
) -> None:
    connection.execute(
        text("delete from planned_claim where episode_version_id = :id"), {"id": version}
    )
    rows = [
        {
            "version": version,
            "claim": claim.id,
            "same": None if claim is idea.claim else idea.id,
            "chapter": chapter.get(idea.id) if claim is idea.claim else None,
        }
        for idea in ideas
        for claim in idea.all
    ]
    if rows:
        connection.execute(
            text("""
                insert into planned_claim (episode_version_id, claim_id, same_as, chapter)
                values (:version, :claim, :same, :chapter)
            """),
            rows,
        )


def nearest(claim: Claim, groups: Sequence[Sequence[Claim]]) -> int:
    """The chapter with the most claims from the same place. The last one, if there is none."""
    under = Counter[int]()
    for number, group in enumerate(groups):
        for one in group:
            if one.document_version_id == claim.document_version_id:
                under[number] += 1 + 1000 * (one.heading == claim.heading)
    return max(under, key=lambda number: under[number]) if under else len(groups) - 1
