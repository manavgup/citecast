"""What Studio shows while a podcast is made, and the list of a person's podcasts (ES-06 10)."""

from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from api.database import engine
from api.models.contract import NoModelError, SettingsError
from api.models.settings import model
from api.playback.sources import by_test_model, quoted
from api.review import approvals
from api.review.access import Open, people
from api.writing import claims, making
from api.writing.compare import Idea
from api.writing.ledger import documents, read_ledger
from api.writing.plan import coverage, parts


def progress(connection: Connection, episode: Open) -> dict[str, Any]:
    """The answer of `GET /episode-versions/{id}/making`."""
    version = episode.version
    row = making.look(connection, version)
    title = connection.execute(
        text("select title from episode_version where id = :id"), {"id": version}
    ).scalar_one()
    used = documents(connection, version)
    done, every = claims.progress(connection, [one.id for one in used])
    found = making.chapters(connection, version)
    given = approvals.counting(connection, version)
    series = connection.execute(
        text("""
            select e.series_id, e.part, e.live_questions,
              (select count(*) from episode o where o.series_id = e.series_id) as parts
            from episode e where e.id = :id
        """),
        {"id": episode.episode},
    ).one()
    return {
        "episode_id": episode.episode,
        "episode_version_id": version,
        "number": episode.number,
        "title": title,
        "mine": episode.mine,
        "published": episode.published,
        "withdrawn": episode.withdrawn,
        "part": series.part,
        "parts": max(1, series.parts),
        "goal": row.goal,
        "persona": row.persona,
        "template": row.template,
        "tone": row.tone,
        "request": row.request,
        "wanted_minutes": row.wanted_minutes,
        "voices": making.master(connection, version).voices,
        "made_by": row.made_by,
        "test_model": by_test_model(connection, version),
        "host": _host(),
        "documents": [
            {"id": one.id, "name": one.name, "number": one.number, "takes_precedence": one.wins}
            for one in used
        ],
        "status": row.status,
        "step": row.step,
        "needs": row.needs,
        "claims_read": {"done": done, "of": every},
        "limits": row.limits,
        "outline": _outline(connection, version, row) if row.outline else None,
        "chapters": [
            {
                "number": one.number,
                "title": one.title,
                "step": _step(one, found, row),
                "lines": len(one.lines),
                "duration_ms": one.duration_ms,
            }
            for one in found
        ],
        "duration_ms": sum(one.duration_ms or 0 for one in found),
        "approvals": {one.kind: one.shown() for one in reversed(given)},
        "hashes": approvals.hashes(connection, version),
        "people": people(connection, episode.episode),
        "label": approvals.label(connection, version),
    }


def _host() -> str:
    """Where the model is, for "We could not reach the model at ..."."""
    try:
        return model().about().host
    except (NoModelError, SettingsError):
        return ""


def _step(one: making.Chapter, every: list[making.Chapter], row: Any) -> str:
    """One of waiting, writing, speaking, done and needs_you (ES-06 section 10)."""
    asked = {need.get("chapter") for need in row.needs if need["kind"] in ("model", "words")}
    if one.number in asked or (one.lines and not one.fine):
        return "needs_you"
    if one.lines:
        return "speaking" if one.duration_ms is None else "done"
    first = next((other.number for other in every if not other.lines), None)
    return "writing" if one.number == first and row.status in making.ACTIVE else "waiting"


def _outline(connection: Connection, version: UUID, row: Any) -> dict[str, Any]:
    ideas = read_ledger(connection, version)
    names = {idea.id: idea for idea in ideas}
    found = connection.execute(
        text("""
            select c.*, l.name from conflict c left join listener l on l.id = c.settled_by
            where c.episode_version_id = :id order by c.must_keep desc, c.created_at, c.id
        """),
        {"id": version},
    ).all()
    sides = [names[key] for one in found for key in (one.claim_a, one.claim_b) if key in names]
    marked = quoted(connection, (str(idea.claim.quote_id) for idea in sides))
    chapters: list[dict[str, Any]] = row.outline["chapters"]
    return row.outline | {
        "minutes": round(sum(chapter["minutes"] for chapter in chapters), 1),
        "parts": parts(row.outline),
        "chapters": [
            {"number": number}
            | chapter
            | {"claims": [_claim(idea) for idea in ideas if idea.chapter == number]}
            for number, chapter in enumerate(chapters, 1)
        ],
        "coverage": coverage(connection, version),
        "conflicts": [
            {
                "id": one.id,
                "about": one.about,
                "must_keep": one.must_keep,
                "settled": one.settled,
                "settled_by": one.name,
                "settled_at": one.settled_at,
                "a": _claim(names[one.claim_a])
                | {"passage": marked[str(names[one.claim_a].claim.quote_id)]},
                "b": _claim(names[one.claim_b])
                | {"passage": marked[str(names[one.claim_b].claim.quote_id)]},
            }
            for one in found
            if one.claim_a in names and one.claim_b in names
        ],
    }


def _claim(idea: Idea) -> dict[str, Any]:
    return {
        "id": idea.id,
        "statement": idea.claim.statement,
        "conditions": [one.text for one in idea.claim.conditions],
        "must_keep": idea.must_keep,
        "document": idea.claim.document,
        "heading": idea.claim.heading,
        "page": idea.claim.page,
    }


def podcasts(person: UUID) -> list[dict[str, Any]]:
    """Their own, and those they review, the newest podcast first.

    The newest version of each, and the newest published one, which people can still hear while a
    newer one is made.
    """
    query = """
        with mine as (
          select e.id, e.created_at, e.withdrawn_at, max(v.number) as newest,
            max(v.number) filter (where v.published_at is not null) as published
          from episode e join episode_version v on v.episode_id = e.id
          where e.owner_id = :person or e.withdrawn_at is null and exists (
            select 1 from episode_person p where p.episode_id = e.id
              and p.listener_id = :person and p.role = 'reviewer')
          group by e.id)
        select v.id, m.created_at from mine m join episode_version v on v.episode_id = m.id
        where v.number = m.published or m.withdrawn_at is null and v.number = m.newest
        order by m.created_at desc, m.id, v.number desc
    """
    with engine().connect() as connection:
        rows = connection.execute(text(query), {"person": person}).all()
    result: list[dict[str, Any]] = []
    for row in rows:
        # One at a time, so that a long list does not hold every podcast's row.
        with engine().begin() as connection:
            making.look(connection, row.id)
            result.append(_short(connection, row.id, person))
    return result


def _short(connection: Connection, version: UUID, person: UUID) -> dict[str, Any]:
    row = connection.execute(
        text("""
            select v.id as episode_version_id, e.id as episode_id, v.title, v.number,
              v.published_at, m.status, m.step, m.needs, m.persona, e.owner_id = :person as mine,
              l.name as owner, e.series_id, e.part, e.withdrawn_at, e.withdrawn_why,
              (select count(*) from episode o where o.series_id = e.series_id) as parts,
              (select count(*) from chapter c where c.episode_version_id = v.id) as chapters,
              exists (select 1 from episode_document d
                join document_version x on x.id = d.document_version_id
                join document_version n on n.document_id = x.document_id and n.number > x.number
                where d.episode_version_id = v.id
                  and n.state in ('ready', 'part_read')) as source_updated
            from episode_version v join episode e on e.id = v.episode_id
            join making m on m.episode_version_id = v.id join listener l on l.id = e.owner_id
            where v.id = :id
        """),
        {"id": version, "person": person},
    ).mappings()
    return dict(row.one()) | {"label": approvals.label(connection, version)}
