"""The job that plans a podcast, and changes that its creator makes to the plan (ES-06 5)."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, replace
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.database import engine
from api.documents.search import find
from api.models.ask import ask
from api.writing import making, prompts
from api.writing.checks import Sentence, check_in_code, names_in
from api.writing.choices import choices
from api.writing.claims import misquoted, read_claims
from api.writing.compare import Disagreement, compare
from api.writing.ledger import Idea, documents, read_ledger, save_plan
from api.writing.limits import limits, usable_words, used_by
from api.writing.making import NotAllowedError
from api.writing.outline import (
    CHOICE,
    MINUTES_PER_CLAIM,
    OutlineReply,
    Planned,
    chapters_for,
    even_out,
    keep_together,
    make_right,
    put,
    rank,
    room_for,
    share_out,
)
from workers.queue import Commit

TITLE_CODES = ("number", "name", "address", "cannot_say")


def plan_episode(payload: dict[str, Any]) -> Commit:
    version = UUID(payload["episode_version_id"])
    with engine().connect() as connection:
        row = _read(connection, version)
        used = documents(connection, version)
        ids = [one.id for one in used]
        texts = making.passages(connection, ids)
        poor = [one.name for one in used if misquoted(connection, one.id)]
        found = connection.execute(
            text("select * from conflict where episode_version_id = :id"), {"id": version}
        ).all()
        # Planned before: the claims are compared once.
        ideas = read_ledger(connection, version) if row.limits else []
        claims = [] if ideas else read_claims(connection, ids)
        earlier: dict[str, Any] = row.outline or {}
        wish = f"{row.goal} {row.request or ''} {earlier.get('wish') or ''}"
        fit = {one.id: one.score for one in find(connection, ids, wish, 200)}
    wins = {one.id for one in used if one.wins}
    if ideas:
        conflicts = [Disagreement(r.claim_a, r.claim_b, r.about, r.must_keep) for r in found]
        settled = {(r.claim_a, r.claim_b): r.settled for r in found}
    else:
        ideas, conflicts = compare(claims)
        settled = {(one.a, one.b): _by_precedence(one, ideas, wins) for one in conflicts}
    lost = losers(settled)
    kinds = choices().personas[row.persona].kinds
    usable = [i for i in ideas if i.id not in lost and used_by(kinds, i.claim.kind, i.must_keep)]
    must = sum(idea.must_keep for idea in usable)
    allowed = limits(usable_words(texts), len(usable), must)
    if allowed is None or not usable:
        return lambda c: _give_up(c, payload, "too_little_text")
    limit = asdict(allowed)
    if allowed.rules_do_not_fit:
        return lambda c: _do_not_fit(c, payload, limit)
    minutes = min(max(row.wanted_minutes, allowed.shortest), allowed.maximum)
    notes: list[dict[str, Any]] = []
    if minutes != row.wanted_minutes:
        code = "lowered" if minutes < row.wanted_minutes else "raised"
        why = {"wanted": row.wanted_minutes, "minutes": minutes, "reason": allowed.reason}
        notes.append({"code": code} | why)
    notes += [{"code": "misquoted", "document": name} for name in poor]
    ranked = rank(usable, kinds, fit)
    together = [(one.a, one.b) for one in conflicts if settled[one.a, one.b] in (None, "both")]
    reply, names = _ask(row, usable, ranked, minutes, together)
    planned = _checked_titles(make_right(reply, names, ranked, minutes, together), texts)
    title = _title(reply.title.strip(), planned, texts) or row.goal
    unsupported = [line.strip()[:300] for line in reply.not_supported if line.strip()][:10]

    def commit(connection: Connection) -> None:
        if making.held(connection, payload) is None:
            return
        for one in [] if found else conflicts:
            _save_conflict(connection, version, one, settled[one.a, one.b])
        outline: dict[str, Any] = {
            "wish": earlier.get("wish"),
            "not_supported": unsupported,
            "notes": notes,
        }
        save(connection, version, title, planned, ideas, outline, limit)
        making.refresh(connection, version)

    return commit


def _read(connection: Connection, version: UUID) -> Any:
    query = "select * from making where episode_version_id = :id"
    return connection.execute(text(query), {"id": version}).one()


def _by_precedence(one: Disagreement, ideas: Sequence[Idea], wins: set[UUID]) -> str | None:
    """A document that takes precedence settles it, unless both do."""
    where = {idea.id: idea.claim.document_version_id in wins for idea in ideas}
    return {(True, False): "a", (False, True): "b"}.get((where[one.a], where[one.b]))


def losers(settled: Mapping[tuple[UUID, UUID], str | None]) -> set[UUID]:
    """The claims that are left out because the other side was chosen."""
    lost = {b for (_, b), side in settled.items() if side == "a"}
    return lost | {a for (a, _), side in settled.items() if side == "b"}


def _give_up(connection: Connection, payload: dict[str, Any], why: str) -> None:
    if making.held(connection, payload):
        making.fail(connection, UUID(payload["episode_version_id"]), why)


def _do_not_fit(connection: Connection, payload: dict[str, Any], limit: dict[str, Any]) -> None:
    version = UUID(payload["episode_version_id"])
    if making.held(connection, payload) is None:
        return
    need = {"kind": "rules_do_not_fit", "minutes": limit["shortest"], "maximum": limit["maximum"]}
    making.change_needs(connection, version, lambda needs: [*needs, need])
    making.refresh(connection, version)


def _ask(
    row: Any,
    usable: Sequence[Idea],
    ranked: Sequence[Idea],
    minutes: int,
    together: Sequence[tuple[UUID, UUID]],
) -> tuple[OutlineReply, dict[str, Idea]]:
    room = room_for(minutes)
    must = sum(idea.must_keep for idea in ranked)
    best = {idea.id for idea in ranked[: max(must, int(room * CHOICE))]}
    # In reading order, so that claims that belong together stand together.
    offered = [idea for idea in usable if idea.id in best]
    names = {f"c{number}": idea for number, idea in enumerate(offered, 1)}
    short = {idea.id: name for name, idea in names.items()}
    chosen, earlier = choices(), dict[str, Any](row.outline or {})
    data: dict[str, Any] = {
        "goal": row.goal,
        "persona": chosen.personas[row.persona].about,
        "format": chosen.formats[row.template].shape,
        "request": row.request,
        "note": earlier.get("wish"),
        "chapters": chapters_for(minutes),
        "room": room,
        "claims": [
            {
                "id": name,
                "statement": idea.claim.statement,
                "kind": idea.claim.kind,
                "must_keep": idea.must_keep,
                "document": idea.claim.document,
                "heading": idea.claim.heading,
            }
            for name, idea in names.items()
        ],
        "disagree": [[short[a], short[b]] for a, b in together if a in short and b in short],
    }
    return ask("outline", prompts.OUTLINE, data, OutlineReply), names


def _checked_titles(planned: Sequence[Planned], texts: Sequence[str]) -> list[Planned]:
    """A title that says something its claims do not becomes a number."""
    known = names_in(texts)
    return [
        chapter
        if chapter.title and _says_only(chapter.title, chapter.ideas, known)
        else replace(chapter, title=f"Chapter {number}")
        for number, chapter in enumerate(planned, 1)
    ]


def _title(title: str, planned: Sequence[Planned], texts: Sequence[str]) -> str | None:
    ideas = [idea for chapter in planned for idea in chapter.ideas]
    return title[:200] if title and _says_only(title, ideas, names_in(texts)) else None


def _says_only(title: str, ideas: Sequence[Idea], known: frozenset[str]) -> bool:
    sources = {str(number): idea.source for number, idea in enumerate(ideas)}
    line = [Sentence(title, tuple(sources))]
    return not any(p.code in TITLE_CODES for p in check_in_code(line, sources, known, {}))


def save(
    connection: Connection,
    version: UUID,
    title: str,
    planned: Sequence[Planned],
    ideas: Sequence[Idea],
    outline: dict[str, Any],
    limit: dict[str, Any],
) -> None:
    """The plan as it stands. Nobody has approved it yet."""
    planned = [chapter for chapter in planned if chapter.ideas]
    places = {idea.id: n for n, chapter in enumerate(planned, 1) for idea in chapter.ideas}
    save_plan(connection, version, ideas, places)
    chapters = [
        {
            "title": chapter.title,
            "serves_goal": chapter.serves_goal,
            "minutes": round(len(chapter.ideas) * MINUTES_PER_CLAIM, 1),
        }
        for chapter in planned
    ]
    outline = outline | {"chapters": chapters}
    connection.execute(
        text("""
            update making set outline = :outline, limits = :limits, step = 'outline'
            where episode_version_id = :id
        """),
        {"id": version, "outline": json.dumps(outline), "limits": json.dumps(limit)},
    )
    connection.execute(
        text("update episode_version set title = :title where id = :id"),
        {"id": version, "title": title},
    )


def _save_conflict(
    connection: Connection, version: UUID, one: Disagreement, settled: str | None
) -> None:
    connection.execute(
        text("""
            insert into conflict (id, episode_version_id, claim_a, claim_b, about, must_keep,
              settled, settled_at)
            values (:id, :version, :a, :b, :about, :must, cast(:settled as text),
              case when cast(:settled as text) is not null then now() end)
        """),
        {
            "id": uuid4(),
            "version": version,
            "a": one.a,
            "b": one.b,
            "about": one.about,
            "must": one.must_keep,
            "settled": settled,
        },
    )


# Changes by the creator


def _planned(row: Any, ideas: Sequence[Idea]) -> list[Planned]:
    return [
        Planned(c["title"], c["serves_goal"], tuple(i for i in ideas if i.chapter == number))
        for number, c in enumerate(row.outline["chapters"], 1)
    ]


def change_outline(
    connection: Connection, version: UUID, title: str, chapters: Sequence[tuple[int, str]]
) -> None:
    """The new order and titles, by the old numbers. A number that is missing is removed."""
    row = making.lock(connection, version)
    if row.step != "outline" or row.status not in making.ACTIVE:
        raise NotAllowedError("not_allowed")
    ideas = read_ledger(connection, version)
    old = _planned(row, ideas)
    numbers = [number for number, _ in chapters]
    if (
        not numbers
        or len(set(numbers)) != len(numbers)
        or not set(numbers) <= set(range(1, len(old) + 1))
    ):
        raise NotAllowedError("unknown_chapter")
    new = [replace(old[number - 1], title=name) for number, name in chapters]
    for number, gone in enumerate(old, 1):
        if number in numbers:
            continue
        # A rule stays, whatever chapter it was in: it moves to the neighbour that is left.
        near = min(range(len(new)), key=lambda n: abs(numbers[n] - number))
        rules = tuple(idea for idea in gone.ideas if idea.must_keep)
        new[near] = replace(new[near], ideas=(*new[near].ideas, *rules))
    if any(
        len(chapter.ideas) > len(old[n - 1].ideas) for chapter, n in zip(new, numbers, strict=True)
    ):
        new = even_out(new, len(new))
    save(connection, version, title, new, ideas, row.outline, row.limits)
    making.refresh(connection, version)


def remove_refused(
    connection: Connection, version: UUID, number: int, approved: Callable[[], None]
) -> None:
    """The podcast goes on without a chapter that the model would not write.

    The other chapters keep their numbers, because their lines and audio have them. `approved`
    saves that the outline without it is what this person wants.
    """
    row = making.lock(connection, version)
    refused = {need["chapter"] for need in row.needs if need["kind"] == "model"}
    if number not in refused or row.status not in making.ACTIVE:
        raise NotAllowedError("not_allowed")
    if number == 1:  # it says that the episode is AI-generated
        raise NotAllowedError("first_chapter")
    if any(i.must_keep and i.chapter == number for i in read_ledger(connection, version)):
        raise NotAllowedError("must_keep")
    who = {"id": version, "number": number}
    query = "update planned_claim set chapter = null where episode_version_id = :id"
    connection.execute(text(f"{query} and chapter = :number"), who)
    query = "delete from chapter where episode_version_id = :id and number = :number"
    connection.execute(text(query), who)
    row.outline["chapters"][number - 1] |= {"minutes": 0, "removed": True}
    connection.execute(
        text("update making set outline = :outline where episode_version_id = :id"),
        {"id": version, "outline": json.dumps(row.outline)},
    )
    making.change_needs(
        connection,
        version,
        lambda needs: [n for n in needs if (n["kind"], n.get("chapter")) != ("model", number)],
    )
    approved()
    making.go_on(connection, version)


def plan_again(connection: Connection, version: UUID, note: str | None) -> None:
    row = making.lock(connection, version)
    if row.step != "outline" or row.status not in making.ACTIVE:
        raise NotAllowedError("not_allowed")
    connection.execute(
        text("""
            update making set step = 'plan', outline = outline || cast(:wish as jsonb)
            where episode_version_id = :id
        """),
        {"id": version, "wish": json.dumps({"wish": note})},
    )
    making.start_again(connection, version, drop=())


def settle_conflict(connection: Connection, key: UUID, side: str, person: UUID) -> None:
    """Can be changed until the outline is approved. The claim that loses leaves the plan."""
    query = "select * from conflict where id = :id"
    one = connection.execute(text(query), {"id": key}).one()
    version = one.episode_version_id
    row = making.lock(connection, version)
    if row.step != "outline":
        raise NotAllowedError("not_allowed")
    connection.execute(
        text("""
            update conflict set settled = :side, settled_by = :person, settled_at = now()
            where id = :id
        """),
        {"id": key, "side": side, "person": person},
    )
    query = "select * from conflict where episode_version_id = :id"
    every = connection.execute(text(query), {"id": version}).all()
    lost = losers({(r.claim_a, r.claim_b): r.settled for r in every})
    ideas = read_ledger(connection, version)
    names = {idea.id: idea for idea in ideas}
    planned = [
        replace(chapter, ideas=tuple(idea for idea in chapter.ideas if idea.id not in lost))
        for chapter in _planned(row, ideas)
    ]
    placed = {idea.id for chapter in planned for idea in chapter.ideas}
    # A side that was left out before comes back.
    for back in (one.claim_a, one.claim_b):
        if back not in lost and back not in placed:
            planned = put(planned, names[back])
    planned = keep_together(planned, [(one.claim_a, one.claim_b)] if side == "both" else [])
    query = "select title from episode_version where id = :id"
    title = connection.execute(text(query), {"id": version}).scalar_one()
    save(connection, version, title, planned, ideas, row.outline, row.limits)
    making.refresh(connection, version)


def coverage(connection: Connection, version: UUID) -> list[dict[str, Any]]:
    """For each document and heading: how many points were found, and which are not used."""
    rows: dict[tuple[str, str | None], dict[str, Any]] = {}
    for idea in read_ledger(connection, version):
        place = (idea.claim.document, idea.claim.heading)
        empty: dict[str, Any] = {
            "document": place[0],
            "heading": place[1],
            "found": 0,
            "used": 0,
            "left_out": [],
        }
        row = rows.setdefault(place, empty)
        row["found"] += 1
        if idea.chapter is None:
            row["left_out"].append(idea.claim.statement)
        else:
            row["used"] += 1
    return list(rows.values())


def parts(outline: dict[str, Any]) -> list[int]:
    return share_out([c["minutes"] for c in outline["chapters"] if not c.get("removed")])
