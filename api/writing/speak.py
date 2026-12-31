"""The sound of a chapter, and the last look at a finished podcast (ES-06 sections 7 and 8)."""

import json
from collections import Counter
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from api.speech import audio_jobs
from api.speech.contract import RejectedError
from api.writing import making
from api.writing.ledger import Idea, read_ledger
from workers.queue import Commit

NEAR = 0.1  # of the length that was planned
REPEATED = 0.05  # of the claims


def chapter_audio(payload: dict[str, Any]) -> Commit:
    if "run" not in payload:
        return audio_jobs.chapter_audio(payload)
    version, number = UUID(payload["episode_version_id"]), payload["chapter"]
    try:
        row = audio_jobs.speak_chapter(version, number, payload.get("fallback", False))
    except RejectedError as error:
        if not error.words:
            raise
        words = list(error.words)
        return lambda c: _ask_for_words(c, payload, words)

    def commit(connection: Connection) -> None:
        if making.held(connection, payload, finished=True) is None:
            return
        now = next(one for one in making.chapters(connection, version) if one.number == number)
        # A line that was edited meanwhile has queued this chapter again.
        if now.content == payload["lines"]:
            audio_jobs.save_chapter(connection, row | {"lines": now.content})
            making.change_needs(connection, version, lambda needs: without_words(needs, number))
        making.go_on(connection, version)

    return commit


def without_words(needs: list[dict[str, Any]], chapter: int) -> list[dict[str, Any]]:
    return [n for n in needs if not (n["kind"] == "words" and n["chapter"] == chapter)]


def _ask_for_words(connection: Connection, payload: dict[str, Any], words: list[str]) -> None:
    """The voice does not know them. A person says how to say them (EPI-009)."""
    version, number = UUID(payload["episode_version_id"]), payload["chapter"]
    if making.held(connection, payload, finished=True) is None:
        return
    need = {"kind": "words", "chapter": number, "words": words}
    making.change_needs(connection, version, lambda needs: [*without_words(needs, number), need])
    making.go_on(connection, version)


def finish_episode(payload: dict[str, Any]) -> Commit:
    """Everything that is ready is checked again, together. Nothing here is slow."""
    version = UUID(payload["episode_version_id"])

    def commit(connection: Connection) -> None:
        row = making.held(connection, payload)
        if row is None or row.step != "finish":
            return
        chapters = making.chapters(connection, version)
        ideas = [idea for idea in read_ledger(connection, version) if idea.chapter is not None]
        if any(not one.fine or one.duration_ms is None for one in chapters):
            making.go_on(connection, version)
            return
        lost = [str(idea.id) for idea in ideas if idea.must_keep and idea.used_in is None]
        minutes = sum(one.duration_ms or 0 for one in chapters) / 60_000
        planned = sum(chapter["minutes"] for chapter in row.outline["chapters"])
        notes = [n for n in row.outline["notes"] if n["code"] not in ("short", "long", "repeats")]
        needs = [n for n in row.needs if n["kind"] not in ("length", "claim")]
        if lost:
            needs.append({"kind": "claim", "claims": lost})
        if round(minutes, 1) > row.limits["maximum"] * (1 + NEAR):
            cuts = _shortest_cuts(connection, chapters, ideas, minutes - row.limits["maximum"])
            over = {"minutes": round(minutes, 1), "maximum": row.limits["maximum"], "cuts": cuts}
            needs.append({"kind": "length"} | over)
        elif abs(minutes - planned) > NEAR * planned:
            code = "short" if minutes < planned else "long"
            notes.append({"code": code, "minutes": round(minutes, 1), "wanted": round(planned, 1)})
        if (share := _repeated(connection, chapters, ideas)) > REPEATED:
            notes.append({"code": "repeats", "share": round(share, 2)})
        connection.execute(
            text("""
                update making set step = 'done', needs = :needs, outline = :outline
                where episode_version_id = :id
            """),
            {
                "id": version,
                "needs": json.dumps(needs),
                "outline": json.dumps(row.outline | {"notes": notes}),
            },
        )
        making.refresh(connection, version)

    return commit


def _claims_of(connection: Connection, chapters: list[making.Chapter]) -> dict[UUID, list[UUID]]:
    query = (
        "select segment_version_id, claim_ids from line_check where segment_version_id = any(:ids)"
    )
    lines = [line.segment.id for one in chapters for line in one.lines]
    return {key: ids for key, ids in connection.execute(text(query), {"ids": lines})}


def _repeated(connection: Connection, chapters: list[making.Chapter], ideas: list[Idea]) -> float:
    """The share of claims that come back later. A recap in another chapter does not count."""
    states, home = _claims_of(connection, chapters), {idea.id: idea.chapter for idea in ideas}
    told, again = set[UUID](), set[UUID]()
    for chapter in chapters:
        before: set[UUID] = set()
        for line in chapter.lines:
            here = {
                key for key in states.get(line.segment.id, ()) if home.get(key) == chapter.number
            }
            # Two hosts who talk about one claim, line after line, do not repeat it.
            again |= (here & told) - before
            told |= here
            before = here or before
    return len(again) / len(ideas) if ideas else 0


def _shortest_cuts(
    connection: Connection, chapters: list[making.Chapter], ideas: list[Idea], minutes: float
) -> list[str]:
    """Lines that can go, enough to bring it down to the maximum, the least important first."""
    states = _claims_of(connection, chapters)
    copies = Counter(key for ids in states.values() for key in ids)
    rules = {idea.id for idea in ideas if idea.must_keep}
    free = [
        line
        for one in chapters
        for line in one.lines[1:]
        if not any(key in rules and copies[key] == 1 for key in states.get(line.segment.id, ()))
    ]
    # A link holds no fact, so it goes before a claim does.
    free.sort(key=lambda line: (len(states.get(line.segment.id, ())), str(line.segment.id)))
    query = """
        select segment_version_id, max(duration_ms) from audio_render
        where segment_version_id = any(:ids) and state = 'finished' group by 1
    """
    ids = {"ids": [line.segment.id for line in free]}
    lengths = {key: length for key, length in connection.execute(text(query), ids)}
    left, cuts = minutes * 60_000, list[str]()
    for line in free:
        if left <= 0:
            break
        cuts.append(str(line.segment.id))
        left -= lengths.get(line.segment.id, 0)
    return cuts
