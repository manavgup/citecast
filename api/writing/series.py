"""From an approved outline to chapters that can be written, in one episode or several (ES-06 9)."""

import json
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.writing import making
from api.writing.ledger import read_ledger, save_plan
from api.writing.making import Wishes
from api.writing.outline import share_out

# Copies the approval of the whole outline to another part: that part, then the first one.
Copy = Callable[[Connection, UUID, UUID], None]


def start_writing(connection: Connection, version: UUID, copy_approval: Copy) -> None:
    row = making.lock(connection, version)
    chapters: list[dict[str, Any]] = row.outline["chapters"]
    counts = share_out([chapter["minutes"] for chapter in chapters])
    if len(counts) > 1:
        _split(connection, version, row, counts, copy_approval)
    else:
        _add_chapters(connection, version, chapters)
    making.go_on(connection, version)


def _add_chapters(connection: Connection, version: UUID, chapters: list[dict[str, Any]]) -> None:
    connection.execute(
        text("insert into chapter (episode_version_id, number, title) values (:id, :n, :title)"),
        [{"id": version, "n": n, "title": c["title"]} for n, c in enumerate(chapters, 1)],
    )
    connection.execute(
        text("""
            update making set step = 'chapters', status = 'being_made'
            where episode_version_id = :id
        """),
        {"id": version},
    )


def _split(
    connection: Connection, first: UUID, row: Any, counts: list[int], copy_approval: Copy
) -> None:
    """Each part gets its own chapters and claims, so no part explains a claim of another."""
    episode = connection.execute(
        text("""
            select e.*, v.title from episode e join episode_version v on v.episode_id = e.id
            where v.id = :id
        """),
        {"id": first},
    ).one()
    ideas = read_ledger(connection, first)
    ids = making.documents_of(connection, first)
    wins = connection.execute(
        text("""
            select document_version_id from episode_document
            where episode_version_id = :id and wins
        """),
        {"id": first},
    ).scalars()
    wins = list(wins)
    voices = making.master(connection, first).voices
    begin = 0
    for part, count in enumerate(counts, 1):
        chapters = row.outline["chapters"][begin : begin + count]
        minutes = max(1, round(sum(chapter["minutes"] for chapter in chapters)))
        if part == 1:
            version, key = first, episode.id
            query = "update episode set series_id = id where id = :id"
            connection.execute(text(query), {"id": key})
        else:
            key = uuid4()
            connection.execute(
                text("""
                    insert into episode (id, collection_id, owner_id, series_id, part,
                      live_questions)
                    values (:id, :collection, :owner, :series, :part, :questions)
                """),
                {
                    "id": key,
                    "collection": episode.collection_id,
                    "owner": episode.owner_id,
                    "series": episode.id,
                    "part": part,
                    "questions": episode.live_questions,
                },
            )
            connection.execute(
                text("""
                    insert into episode_person (episode_id, listener_id, role)
                    select :new, listener_id, role from episode_person where episode_id = :old
                """),
                {"new": key, "old": episode.id},
            )
            wishes = Wishes(
                ids,
                wins,
                row.goal,
                row.persona,
                row.template,
                row.tone,
                row.request,
                voices,
                minutes,
            )
            version = making.add_version(connection, key, 1, wishes, row.made_by)
        notes: list[dict[str, Any]] = row.outline["notes"] if part == 1 else []
        outline = row.outline | {"chapters": chapters, "notes": notes}
        connection.execute(
            text("""
                update making set outline = :outline, limits = :limits, wanted_minutes = :minutes
                where episode_version_id = :id
            """),
            {
                "id": version,
                "outline": json.dumps(outline),
                "limits": json.dumps(row.limits | {"maximum": min(row.limits["maximum"], 60)}),
                "minutes": minutes,
            },
        )
        connection.execute(
            text("update episode_version set title = :title where id = :id"),
            {"id": version, "title": f"{episode.title}, part {part} of {len(counts)}"},
        )
        places = {
            idea.id: idea.chapter - begin
            for idea in ideas
            if idea.chapter is not None and begin < idea.chapter <= begin + count
        }
        # Those that are not used stay with part 1, for its list of what is covered.
        here = [i for i in ideas if i.id in places or (part == 1 and i.chapter is None)]
        save_plan(connection, version, here, places)
        if part > 1:
            _copy_conflicts(connection, first, version)
        _add_chapters(connection, version, chapters)
        copy_approval(connection, version, first)
        begin += count


def _copy_conflicts(connection: Connection, first: UUID, version: UUID) -> None:
    connection.execute(
        text("""
            insert into conflict (id, episode_version_id, claim_a, claim_b, about, must_keep,
              settled, settled_by, settled_at)
            select gen_random_uuid(), :version, claim_a, claim_b, about, must_keep, settled,
              settled_by, settled_at
            from conflict where episode_version_id = :first
              and claim_a in (select claim_id from planned_claim
                              where episode_version_id = :version)
        """),
        {"first": first, "version": version},
    )
