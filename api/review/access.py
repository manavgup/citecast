"""Who may open a podcast that is not published, and what they may do with it (ES-07 section 3).

Listening to a published one is decided by `may_hear` in the database.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Connection, text

from api.playback.branches import NotFoundError
from api.writing.making import NotAllowedError


@dataclass(frozen=True)
class Open:
    """An episode version, as this person may see it."""

    version: UUID
    episode: UUID
    collection: UUID
    owner: UUID
    number: int
    title: str
    published: bool
    withdrawn: bool
    person: UUID

    @property
    def mine(self) -> bool:
        return self.owner == self.person


def open_version(
    connection: Connection, version: UUID, person: UUID, *, owner_only: bool = False
) -> Open:
    """For the owner and the reviewers. To anyone else it does not exist."""
    row = connection.execute(
        text("""
            select v.id as version, e.id as episode, e.collection_id as collection,
              e.owner_id as owner, v.number, v.title, v.published_at is not null as published,
              e.withdrawn_at is not null as withdrawn
            from episode_version v join episode e on e.id = v.episode_id
            where v.id = :id and (e.owner_id = :person or e.withdrawn_at is null and exists (
              select 1 from episode_person p where p.episode_id = e.id
                and p.listener_id = :person and p.role = 'reviewer'))
        """),
        {"id": version, "person": person},
    ).one_or_none()
    if row is None:
        raise NotFoundError
    found = Open(
        row.version,
        row.episode,
        row.collection,
        row.owner,
        row.number,
        row.title,
        row.published,
        row.withdrawn,
        person,
    )
    if owner_only and not found.mine:
        # A reviewer knows that it exists, so this one may say no.
        raise NotAllowedError("only_owner")
    return found


def own_episode(connection: Connection, episode: UUID, person: UUID) -> Any:
    query = "select * from episode where id = :id and owner_id = :person for update"
    row = connection.execute(text(query), {"id": episode, "person": person}).one_or_none()
    if row is None:
        raise NotFoundError
    return row


Role = Literal["reviewer", "listener"]


def people(connection: Connection, episode: UUID) -> list[dict[str, Any]]:
    query = """
        select l.name, p.role from episode_person p join listener l on l.id = p.listener_id
        where p.episode_id = :id order by p.role desc, l.name
    """
    return [dict(row) for row in connection.execute(text(query), {"id": episode}).mappings()]


def set_people(
    connection: Connection, episode: UUID, owner: UUID, wanted: Mapping[str, Role]
) -> None:
    """The whole list. Whoever is not on it loses access at once (REV-012)."""
    own_episode(connection, episode, owner)
    query = "select name, id from listener where name = any(:names)"
    found = {n: key for n, key in connection.execute(text(query), {"names": list(wanted)})}
    if unknown := sorted(wanted.keys() - found.keys()):
        raise NotAllowedError("unknown_people", names=unknown)
    if owner in found.values():
        raise NotAllowedError("owner_is_no_reviewer")
    connection.execute(text("delete from episode_person where episode_id = :id"), {"id": episode})
    if wanted:
        connection.execute(
            text("""
                insert into episode_person (episode_id, listener_id, role)
                values (:episode, :person, :role)
            """),
            [
                {"episode": episode, "person": found[name], "role": role}
                for name, role in wanted.items()
            ],
        )


def withdraw(connection: Connection, episode: UUID, owner: UUID) -> None:
    """It leaves every list, and its addresses answer 404 from now on."""
    own_episode(connection, episode, owner)
    _withdraw(connection, [episode], "owner")


def _withdraw(connection: Connection, episodes: list[UUID], why: str) -> None:
    connection.execute(
        text("""
            update making m set status = 'stopped', run = run + 1
            from episode_version v where v.id = m.episode_version_id
              and v.episode_id = any(:ids) and m.status in ('being_made', 'needs_you')
        """),
        {"ids": episodes},
    )
    connection.execute(
        text("""
            update episode set withdrawn_at = coalesce(withdrawn_at, now()), withdrawn_why = :why
            where id = any(:ids)
        """),
        {"ids": episodes, "why": why},
    )


def restore(connection: Connection, episode: UUID, owner: UUID) -> None:
    if own_episode(connection, episode, owner).withdrawn_why == "document_deleted":
        raise NotAllowedError("document_deleted")
    connection.execute(
        text("update episode set withdrawn_at = null, withdrawn_why = null where id = :id"),
        {"id": episode},
    )


def uses(connection: Connection, document: UUID) -> list[dict[str, Any]]:
    """The podcasts made from any version of this document, for `GET /documents/{id}/uses`."""
    query = """
        select distinct on (e.id) e.id as episode_id, v.id as episode_version_id, v.title,
          m.status, v.published_at is not null as published
        from episode_document d join document_version x on x.id = d.document_version_id
        join episode_version v on v.id = d.episode_version_id
        join episode e on e.id = v.episode_id join making m on m.episode_version_id = v.id
        where x.document_id = :id and e.withdrawn_at is null order by e.id, v.number desc
    """
    return [dict(row) for row in connection.execute(text(query), {"id": document}).mappings()]


def withdraw_uses(connection: Connection, document: UUID) -> None:
    """Call it before a document is deleted, in the same transaction (DOC-010)."""
    query = """
        select distinct v.episode_id from episode_document d
        join document_version x on x.id = d.document_version_id
        join episode_version v on v.id = d.episode_version_id where x.document_id = :id
    """
    found = list(connection.execute(text(query), {"id": document}).scalars())
    _withdraw(connection, found, "document_deleted")
