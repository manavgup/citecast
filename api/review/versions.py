"""A new version of an episode. The published one never changes (ES-07 section 7)."""

from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.documents.library import USABLE
from api.review.access import own_episode
from api.writing import making
from api.writing.making import NotAllowedError, Wishes

# What a correction starts with. The key columns stay the same, except for the version.
COPIED = {
    "episode_document": "document_version_id, wins",
    "chapter": "number, title",
    "planned_claim": "claim_id, same_as, chapter, used_in",
    "line_review": "segment_version_id, reviewer_id, overruled",
    "cut_line": "segment_version_id, chapter, cut_by, why",
    "chapter_audio": "chapter, voices, provider, lines, file_ref, duration_ms, starts",
}


def new_version(
    connection: Connection, episode: UUID, owner: UUID, why: Literal["correct", "documents"]
) -> UUID:
    own_episode(connection, episode, owner)
    old = connection.execute(
        text("""
            select v.id, v.number, v.title, v.sample, v.published_at, m.*, b.id as branch, b.voices
            from episode_version v join making m on m.episode_version_id = v.id
            join branch b on b.episode_version_id = v.id and b.listener_id is null
            where v.episode_id = :id order by v.number desc limit 1
        """),
        {"id": episode},
    ).one()
    if old.published_at is None:
        raise NotAllowedError("draft_exists", episode_version_id=str(old.id))
    if why == "documents":
        return _with_newest_documents(connection, episode, old)
    return _correction(connection, episode, old)


def _correction(connection: Connection, episode: UUID, old: Any) -> UUID:
    """The same documents, outline and lines. Whoever reviewed a line does not do it again."""
    new = uuid4()
    who = {"new": new, "old": old.id, "episode": episode, "number": old.number + 1}
    connection.execute(
        text("""
            insert into episode_version (id, episode_id, number, title, sample)
            select :new, :episode, :number, title, sample from episode_version where id = :old
        """),
        who,
    )
    connection.execute(
        text("""
            insert into making (episode_version_id, goal, persona, template, tone, request,
              wanted_minutes, status, step, limits, outline, made_by)
            select :new, goal, persona, template, tone, request, wanted_minutes, 'ready', 'done',
              limits, outline, made_by
            from making where episode_version_id = :old
        """),
        who,
    )
    for table, columns in COPIED.items():
        connection.execute(
            text(f"""
                insert into {table} (episode_version_id, {columns})
                select :new, {columns} from {table} where episode_version_id = :old
            """),  # noqa: S608 - the names are fixed above
            who,
        )
    connection.execute(
        text("""
            insert into conflict (id, episode_version_id, claim_a, claim_b, about, must_keep,
              settled, settled_by, settled_at)
            select gen_random_uuid(), :new, claim_a, claim_b, about, must_keep, settled,
              settled_by, settled_at
            from conflict where episode_version_id = :old
        """),
        who,
    )
    connection.execute(
        text("""
            insert into approval (id, episode_version_id, kind, approver_id, content_hash,
              created_at)
            select gen_random_uuid(), :new, kind, approver_id, content_hash, created_at
            from approval where episode_version_id = :old and kind = 'outline'
        """),
        who,
    )
    master = {"master": uuid4(), "branch": old.branch}
    connection.execute(
        text("""
            insert into branch (id, episode_version_id, voices)
            select :master, :new, voices from branch where id = :branch
        """),
        who | master,
    )
    connection.execute(
        text("""
            insert into playlist_item (id, branch_id, episode_version_id, order_key, chapter,
              segment_version_id, first_sentence, end_sentence)
            select gen_random_uuid(), :master, :new, order_key, chapter, segment_version_id,
              first_sentence, end_sentence
            from playlist_item where branch_id = :branch
        """),
        who | master,
    )
    return new


def _with_newest_documents(connection: Connection, episode: UUID, old: Any) -> UUID:
    """The same choices. It starts from the claims again."""
    rows = connection.execute(
        text(f"""
            select distinct on (v.document_id) v.id, d.wins
            from episode_document d join document_version was on was.id = d.document_version_id
            join document_version v on v.document_id = was.document_id
            where d.episode_version_id = :id and {USABLE}
            order by v.document_id, v.number desc
        """),  # noqa: S608 - a fixed condition
        {"id": old.id},
    ).all()
    wishes = Wishes(
        [row.id for row in rows],
        [row.id for row in rows if row.wins],
        old.goal,
        old.persona,
        old.template,
        old.tone,
        old.request,
        old.voices,
        old.wanted_minutes,
    )
    version = making.add_version(connection, episode, old.number + 1, wishes, making.made_by())
    making.go_on(connection, version)
    return version
