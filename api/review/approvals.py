"""Approving the outline, the script and the publication (ES-07 sections 3 and 4).

An approval holds a hash of what was approved. It counts only while the present content has the same
hash, so nothing has to be taken back when something changes.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.playback.playlist import read_items
from api.review.access import Open
from api.writing import making
from api.writing.ledger import read_ledger
from api.writing.making import NotAllowedError, digest
from api.writing.series import start_writing

Kind = Literal["outline", "script", "publication"]
Audience = Literal["me", "shared"]


@dataclass(frozen=True)
class Approval:
    kind: str
    by: UUID
    name: str
    at: datetime
    audience: str | None

    def shown(self) -> dict[str, Any]:
        return {"by": self.name, "at": self.at, "audience": self.audience}


def outline_hash(connection: Connection, version: UUID) -> str:
    query = "select * from making where episode_version_id = :id"
    row = connection.execute(text(query), {"id": version}).one()
    claims: dict[int, list[str]] = {}
    for idea in read_ledger(connection, version):
        if idea.chapter is not None:
            claims.setdefault(idea.chapter, []).append(str(idea.id))
    chapters: list[dict[str, Any]] = row.outline["chapters"] if row.outline else []
    return digest(
        [
            [row.goal, row.persona, row.template, row.tone, row.request, row.wanted_minutes],
            [str(one) for one in making.documents_of(connection, version)],
            [[c["title"], sorted(claims.get(n, []))] for n, c in enumerate(chapters, 1)],
        ]
    )


def script_hash(connection: Connection, version: UUID) -> str:
    items = read_items(connection, making.master(connection, version).id)
    return digest([str(item.segment.id) for item in items])


def publication_hash(script: str, audience: str) -> str:
    return digest([script, audience])


def hashes(connection: Connection, version: UUID) -> dict[str, str]:
    script = script_hash(connection, version)
    return {
        "outline": outline_hash(connection, version),
        "script": script,
        "publication_me": publication_hash(script, "me"),
        "publication_shared": publication_hash(script, "shared"),
    }


def counting(connection: Connection, version: UUID) -> list[Approval]:
    """The approvals whose content is still the same, the newest first."""
    now = set(hashes(connection, version).values())
    query = """
        select a.kind, a.approver_id, l.name, a.created_at, a.audience, a.content_hash
        from approval a join listener l on l.id = a.approver_id
        where a.episode_version_id = :id order by a.created_at desc
    """
    return [
        Approval(row.kind, row.approver_id, row.name, row.created_at, row.audience)
        for row in connection.execute(text(query), {"id": version})
        if row.content_hash in now
    ]


def give(
    connection: Connection,
    episode: Open,
    kind: Kind,
    seen: str,
    audience: Audience | None = None,
) -> None:
    """`seen` is the hash of what the person had on the screen."""
    if episode.withdrawn:
        raise NotAllowedError("withdrawn")
    row = making.lock(connection, episode.version)
    name = f"publication_{audience}" if kind == "publication" else kind
    if hashes(connection, episode.version).get(name) != seen:
        raise NotAllowedError("changed")
    match kind:
        case "outline":
            _outline(connection, episode, row)
        case "script":
            _script(connection, episode, row)
        case "publication":
            _publish(connection, episode, audience or "me")
    save(connection, episode.version, kind, episode.person, seen, audience)
    if kind == "outline":
        start_writing(connection, episode.version, _copy_outline_approval)
    if kind == "publication" and not episode.published:
        query = "update episode_version set published_at = now() where id = :id"
        connection.execute(text(query), {"id": episode.version})


def save(
    connection: Connection,
    version: UUID,
    kind: str,
    person: UUID,
    content: str,
    audience: str | None = None,
) -> None:
    connection.execute(
        text("""
            insert into approval (id, episode_version_id, kind, approver_id, content_hash, audience)
            values (:id, :version, :kind, :person, :content, :audience)
        """),
        {
            "id": uuid4(),
            "version": version,
            "kind": kind,
            "person": person,
            "content": content,
            "audience": audience,
        },
    )


def approve_shorter(connection: Connection, episode: Open) -> None:
    content = outline_hash(connection, episode.version)
    save(connection, episode.version, "outline", episode.person, content)


def _copy_outline_approval(connection: Connection, version: UUID, first: UUID) -> None:
    """One approval counts for every part of a series, with the same person and time."""
    connection.execute(
        text("""
            insert into approval (id, episode_version_id, kind, approver_id, content_hash,
              created_at)
            select :id, :version, 'outline', approver_id, :content, created_at from approval
            where episode_version_id = :first and kind = 'outline'
            order by created_at desc limit 1
        """),
        {
            "id": uuid4(),
            "version": version,
            "first": first,
            "content": outline_hash(connection, version),
        },
    )


def _outline(connection: Connection, episode: Open, row: Any) -> None:
    if row.step != "outline" or row.status not in making.ACTIVE:
        raise NotAllowedError("not_allowed")
    query = """
        select 1 from conflict where episode_version_id = :id and must_keep and settled is null
    """
    if connection.execute(text(query), {"id": episode.version}).first():
        raise NotAllowedError("conflict")


def _script(connection: Connection, episode: Open, row: Any) -> None:
    if row.status != "ready":
        raise NotAllowedError("not_ready", needs=row.needs)
    if making.unchecked(connection, episode.version):
        raise NotAllowedError("being_checked")
    query = """
        select segment_version_id from line_review
        where episode_version_id = :id and reviewer_id = :person
    """
    who = {"id": episode.version, "person": episode.person}
    approved = set(connection.execute(text(query), who).scalars())
    left = [
        line.segment.id
        for one in making.chapters(connection, episode.version)
        for line in one.lines
        if line.segment.id not in approved and any(s.citations for s in line.segment.sentences)
    ]
    if left:
        raise NotAllowedError("lines_not_approved", count=len(left))


def _publish(connection: Connection, episode: Open, audience: Audience) -> None:
    """Checks everything again in this one transaction. The database checks most of it too."""
    version = episode.version
    given = counting(connection, version)
    scripts = [one for one in given if one.kind == "script"]
    if not any(one.kind == "outline" for one in given):
        raise NotAllowedError("outline_not_approved")
    if not scripts:
        raise NotAllowedError("script_not_approved")
    others = {one.by for one in scripts if one.by != episode.owner}
    if audience == "me" and not episode.mine:
        raise NotAllowedError("only_owner")
    if audience == "shared":
        if not others:
            raise NotAllowedError("needs_a_reviewer")
        if not episode.mine and episode.person not in others:
            raise NotAllowedError("script_not_approved")
    if episode.published:
        return
    chapters = making.chapters(connection, version)
    if any(not one.fine for one in chapters):
        raise NotAllowedError("line")
    if any(one.duration_ms is None for one in chapters):
        raise NotAllowedError("silent")
    row = making.lock(connection, version)
    if row.status != "ready":
        raise NotAllowedError("not_ready", needs=row.needs)
    if making.unchecked(connection, version):
        raise NotAllowedError("being_checked")
    query = "select publication_gap(:id)"
    gap = connection.execute(text(query), {"id": version}).scalar_one()
    if gap not in (None, "approval"):  # this approval is the one that is missing
        raise NotAllowedError(gap)


def label(connection: Connection, version: UUID) -> str | None:
    """What a listener reads about who checked it. It never says "expert"."""
    row = connection.execute(
        text("""
            select e.owner_id, (
              select array[l.name, a.created_at::date::text]
              from approval a join listener l on l.id = a.approver_id
              where a.episode_version_id = v.id and a.kind = 'script'
                and a.content_hash = :script
                and a.approver_id <> e.owner_id order by a.created_at desc limit 1) as other
            from episode_version v join episode e on e.id = v.episode_id
            where v.id = :id and v.published_at is not null
        """),
        # Only an approval of these words counts, not one of an earlier wording.
        {"id": version, "script": script_hash(connection, version)},
    ).one_or_none()
    if row is None:
        return None
    if row.other is None:
        return "Approved by the person who made it. Not expert-reviewed."
    name, at = row.other
    day = datetime.fromisoformat(at)
    return f"Reviewed by {name} on {day.day} {day:%B %Y}"
