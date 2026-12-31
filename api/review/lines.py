"""The script as a reviewer sees it, and what they can do with a line (ES-07 section 5)."""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.database import engine
from api.playback.branches import NotFoundError
from api.playback.model import Segment
from api.playback.playlist import read_segments
from api.playback.routes import renders_of
from api.playback.sources import quoted
from api.review.access import Open
from api.speech.contract import RejectedError
from api.speech.renders import render, respelled
from api.speech.settings import settings
from api.storage import store
from api.writing import making
from api.writing.checks import Problem, Sentence, Source, check_line, names_in, repair
from api.writing.claims import save_quote
from api.writing.ledger import Idea, documents, read_ledger
from api.writing.making import Line, NotAllowedError
from api.writing.script import (
    FIXED,
    cut,
    problems_json,
    save_check,
    stated,
    suggestion_json,
    update_ledger,
)
from workers.queue import Commit

# A person may say that the judge was wrong. Whatever code can prove has to be fixed.
CAN_OVERRULE = {"support", "name"}
MUST_KEEP = "must_keep"


@dataclass(frozen=True)
class Wording:
    text: str
    citations: tuple[UUID, ...]


def _places(connection: Connection, version: UUID) -> dict[UUID, tuple[int, Line]]:
    """Every line that plays, with its chapter."""
    return {
        line.segment.id: (one.number, line)
        for one in making.chapters(connection, version)
        for line in one.lines
    }


def _checks(connection: Connection, lines: Iterable[UUID]) -> dict[UUID, Any]:
    query = "select * from line_check where segment_version_id = any(:ids)"
    rows = connection.execute(text(query), {"ids": list(lines)})
    return {row.segment_version_id: row for row in rows}


def _edits(connection: Connection, version: UUID) -> dict[UUID, Any]:
    """The newest wording of each line that a person has edited, by segment."""
    query = """
        select distinct on (s.segment_id) s.segment_id, s.id, s.sentences, e.written_by
        from line_edit e join segment_version s on s.id = e.segment_version_id
        where e.episode_version_id = :id order by s.segment_id, s.number desc
    """
    return {row.segment_id: row for row in connection.execute(text(query), {"id": version})}


def _segments(connection: Connection, lines: Iterable[UUID]) -> dict[UUID, UUID]:
    query = "select id, segment_id from segment_version where id = any(:ids)"
    return {row.id: row.segment_id for row in connection.execute(text(query), {"ids": list(lines)})}


# Reading


def state(line: Line, check: Any, approved: bool) -> str:
    if not line.fine:
        return "needs_you"
    if approved:
        return "approved"
    if check and any(one.get("warning") for one in check.problems):
        return "look_at_this"
    return "checked"


def script(connection: Connection, episode: Open) -> dict[str, Any]:
    version = episode.version
    chapters = making.chapters(connection, version)
    every = [line for one in chapters for line in one.lines]
    ids = [line.segment.id for line in every]
    checks, edits = _checks(connection, ids), _edits(connection, version)
    segments = _segments(connection, ids)
    query = """
        select r.segment_version_id, r.reviewer_id, l.name, r.overruled from line_review r
        join listener l on l.id = r.reviewer_id where r.episode_version_id = :id
    """
    reviews: dict[UUID, list[Any]] = {}
    for row in connection.execute(text(query), {"id": version}):
        reviews.setdefault(row.segment_version_id, []).append(row)
    failed = _checks(connection, [row.id for row in edits.values()])

    speakers = {line.segment.id: line.segment.speaker_id for line in every}
    voices = making.master(connection, version).voices
    sounds = renders_of(connection, speakers, voices, episode.person)

    def shown(line: Line) -> dict[str, Any]:
        key = line.segment.id
        check, mine = checks.get(key), reviews.get(key, [])
        approved = any(row.reviewer_id == episode.person for row in mine)
        edit = edits.get(segments[key])
        return {
            "id": key,
            "segment": segments[key],  # stays the same when the words change
            "speaker_id": line.segment.speaker_id,
            "sentences": _sentences(line.segment),
            "factual": any(s.citations for s in line.segment.sentences),
            "fixed": bool(check and check.checked_by == FIXED),
            "state": state(line, check, approved),
            "problems": _of(check, warning=False),
            "warnings": _of(check, warning=True),
            "suggestion": check.suggestion if check else None,
            "claims": [str(claim) for claim in check.claim_ids] if check else [],
            "approved_by": [row.name for row in mine],
            "overruled": [{"by": row.name, "why": row.overruled} for row in mine if row.overruled],
            "render": sounds.get(key),
            "edit": _edit(edit, failed.get(edit.id)) if edit and edit.id != key else None,
        }

    query = """
        select c.segment_version_id as id, c.chapter, c.why, l.name as cut_by
        from cut_line c left join listener l on l.id = c.cut_by
        where c.episode_version_id = :id order by c.chapter, c.created_at
    """
    rows = connection.execute(text(query), {"id": version}).all()
    words = {s.id: s for s in read_segments(connection, [row.id for row in rows])}
    result = [
        {
            "number": one.number,
            "title": one.title,
            "lines": [shown(line) for line in one.lines],
            "cut": [
                {
                    "id": row.id,
                    "speaker_id": words[row.id].speaker_id,
                    "sentences": _sentences(words[row.id]),
                    "why": row.why,
                    "cut_by": row.cut_by,
                }
                for row in rows
                if row.chapter == one.number
            ],
        }
        for one in chapters
    ]
    claims = _claims(connection, version)
    cited = [q for claim in claims.values() for q in claim["quotes"]]
    said = [*(line.segment for line in every), *words.values()]
    said += read_segments(connection, [row.id for row in edits.values()])
    cited += [q for segment in said for sentence in segment.sentences for q in sentence.citations]
    return {"chapters": result, "claims": claims, "passages": quoted(connection, cited)}


def _of(check: Any, *, warning: bool) -> list[dict[str, Any]]:
    problems: list[dict[str, Any]] = check.problems if check else []
    return [one for one in problems if bool(one.get("warning")) is warning]


def _edit(row: Any, check: Any) -> dict[str, Any]:
    """What a person wrote, while it is checked or after it failed. The old line still plays."""
    return {
        "id": row.id,
        "state": "failed" if check else "checking",
        "sentences": [
            {"id": s["id"], "text": " ".join(s["words"]), "citations": s["citations"]}
            for s in row.sentences
        ],
        "problems": _of(check, warning=False),
        "suggestion": check.suggestion if check else None,
    }


def _sentences(segment: Segment) -> list[dict[str, Any]]:
    return [
        {"id": s.id, "text": " ".join(s.words), "citations": list(s.citations)}
        for s in segment.sentences
    ]


def _claims(connection: Connection, version: UUID) -> dict[str, Any]:
    """What each line rests on: the statement, and the conditions that must be said with it."""
    return {
        str(idea.id): {
            "statement": idea.claim.statement,
            "must_keep": idea.must_keep,
            "conditions": [one.text for one in idea.claim.conditions],
            "quotes": idea.quotes,
        }
        for idea in read_ledger(connection, version)
        if idea.chapter is not None
    }


# Deciding


def _to_change(connection: Connection, episode: Open) -> Any:
    row = making.lock(connection, episode.version)
    if episode.published:
        raise NotAllowedError("published")
    if row.status in ("stopped", "failed") or row.step not in ("chapters", "finish", "done"):
        raise NotAllowedError("not_allowed")
    return row


def _review(
    connection: Connection, episode: Open, lines: Sequence[UUID], why: str | None = None
) -> None:
    if lines:
        connection.execute(
            text("""
                insert into line_review (episode_version_id, segment_version_id, reviewer_id,
                  overruled)
                values (:version, :line, :person, :why)
                on conflict (episode_version_id, segment_version_id, reviewer_id)
                  do update set overruled = coalesce(excluded.overruled, line_review.overruled)
            """),
            [
                {"version": episode.version, "line": line, "person": episode.person, "why": why}
                for line in lines
            ],
        )


def approve(connection: Connection, episode: Open, line: UUID) -> None:
    """Also for a published version, so that a second person can review it before it is shared."""
    making.lock(connection, episode.version)
    found = _places(connection, episode.version).get(line)
    if found is None:
        raise NotAllowedError("changed")
    if not found[1].fine:
        raise NotAllowedError("needs_you")
    _review(connection, episode, [line])


def approve_rest(connection: Connection, episode: Open, chapter: int, seen: Sequence[UUID]) -> int:
    """`seen` holds the lines that were on the screen. If others wait now, nothing is approved.

    Leaves out the lines that somebody has to look at one by one, and those with a newer wording.
    """
    making.lock(connection, episode.version)
    lines = [
        line for number, line in _places(connection, episode.version).values() if number == chapter
    ]
    ids = [line.segment.id for line in lines]
    checks, segments = _checks(connection, ids), _segments(connection, ids)
    edits = _edits(connection, episode.version)
    query = """
        select segment_version_id from line_review
        where episode_version_id = :id and reviewer_id = :person
    """
    who = {"id": episode.version, "person": episode.person}
    approved = set(connection.execute(text(query), who).scalars())
    wanted: list[UUID] = []
    for line in lines:
        key = line.segment.id
        edit = edits.get(segments[key])
        if (
            state(line, checks.get(key), key in approved) == "checked"
            and any(s.citations for s in line.segment.sentences)
            and (edit is None or edit.id == key)
        ):
            wanted.append(key)
    if set(seen) != set(wanted):
        raise NotAllowedError("changed")
    _review(connection, episode, wanted)
    return len(wanted)


def _newest(connection: Connection, version: UUID, line: UUID) -> tuple[UUID, UUID, int, Line]:
    """The line that plays, for its own ID or for that of its newest edit."""
    places = _places(connection, version)
    segments = _segments(connection, [*places, line])
    edits = _edits(connection, version)
    for key, (chapter, playing) in places.items():
        if segments[key] == segments.get(line):
            edit = edits.get(segments[key])
            if line != (edit.id if edit else key):
                break
            return key, segments[key], chapter, playing
    raise NotAllowedError("changed")


def edit(connection: Connection, episode: Open, line: UUID, wording: Sequence[Wording]) -> UUID:
    """Saves new words. They play once they have passed every check (REV-007)."""
    _to_change(connection, episode)
    playing, segment, _, old = _newest(connection, episode.version, line)
    _refuse_fixed(connection, playing)
    known = _quotes(connection, episode.version, [c for one in wording for c in one.citations])
    new = uuid4()
    sentences = [
        {
            "id": f"s{number}",
            "words": one.text.split(),
            "citations": list(dict.fromkeys(str(known[c]) for c in one.citations)),
        }
        for number, one in enumerate(wording, 1)
    ]
    connection.execute(
        text("""
            insert into segment_version (id, segment_id, number, speaker_id, origin, sentences)
            select :id, cast(:segment as uuid), max(number) + 1, :speaker, 'script', :sentences
            from segment_version where segment_id = :segment
        """),
        {
            "id": new,
            "segment": segment,
            "speaker": old.segment.speaker_id,
            "sentences": json.dumps(sentences),
        },
    )
    connection.execute(
        text("""
            insert into line_edit (segment_version_id, episode_version_id, written_by)
            values (:id, :version, :person)
        """),
        {"id": new, "version": episode.version, "person": episode.person},
    )
    making.go_on(connection, episode.version)
    return new


def _refuse_fixed(connection: Connection, line: UUID) -> None:
    """The line that says the episode is AI-generated stays as it is (EPI-016)."""
    check = _checks(connection, [line]).get(line)
    if check and check.checked_by == FIXED:
        raise NotAllowedError("fixed")


def _quotes(connection: Connection, version: UUID, wanted: Sequence[UUID]) -> dict[UUID, UUID]:
    """Quotes stay as they are. A passage that a person picked is cited as a whole."""
    query = """
        select p.id, null as quote_id, length(p.text) as past from passage p
        join episode_document d on d.document_version_id = p.document_version_id
        where d.episode_version_id = :id and p.id = any(:wanted)
        union all
        select q.id, q.id, 0 from quote q join passage p on p.id = q.passage_id
        join episode_document d on d.document_version_id = p.document_version_id
        where d.episode_version_id = :id and q.id = any(:wanted)
    """
    rows = connection.execute(text(query), {"id": version, "wanted": list(wanted)}).all()
    found = {row.id: row.quote_id or save_quote(connection, row.id, (0, row.past)) for row in rows}
    if set(wanted) - found.keys():
        raise NotFoundError
    return found


def cut_line(connection: Connection, episode: Open, line: UUID) -> None:
    _to_change(connection, episode)
    playing, _, chapter, _ = _newest(connection, episode.version, line)
    _refuse_fixed(connection, playing)
    others = [key for key in _places(connection, episode.version) if key != playing]
    if _only_here(connection, episode.version, playing, others):
        raise NotAllowedError(MUST_KEEP)
    places = _places(connection, episode.version)
    if sum(number == chapter for number, _ in places.values()) < 2:
        raise NotAllowedError("last_line")
    cut(connection, episode.version, playing, chapter, "cut_by_a_person", episode.person)
    connection.execute(
        text("""
            delete from playlist_item i using branch b
            where b.id = i.branch_id and b.listener_id is null
              and b.episode_version_id = :version and i.segment_version_id = :line
        """),
        {"version": episode.version, "line": playing},
    )
    update_ledger(connection, episode.version)
    _lines_changed(connection, episode.version)


def _only_here(
    connection: Connection, version: UUID, line: UUID, others: Sequence[UUID]
) -> set[UUID]:
    """The must-keep claims that no other line states."""
    checks = _checks(connection, [line, *others])
    here = set(checks[line].claim_ids) if line in checks else set[UUID]()
    there = {key for other in others if other in checks for key in checks[other].claim_ids}
    rules = {idea.id for idea in read_ledger(connection, version) if idea.must_keep}
    return (here - there) & rules


def _lines_changed(connection: Connection, version: UUID) -> None:
    """The podcast has to be finished again: audio of the chapter, length and coverage."""
    connection.execute(
        text("""
            update making set step = 'chapters', needs = (
              select coalesce(jsonb_agg(n), '[]') from jsonb_array_elements(needs) n
              where n ->> 'kind' not in ('length', 'claim'))
            where episode_version_id = :id
        """),
        {"id": version},
    )
    making.go_on(connection, version)


def overrule(connection: Connection, episode: Open, line: UUID, why: str) -> None:
    """A person says that the source does support the line, and why. That also approves it."""
    _to_change(connection, episode)
    playing, _, _, _ = _newest(connection, episode.version, line)
    check = _checks(connection, [line]).get(line)
    codes = {one["code"] for one in _of(check, warning=False)}
    if not codes or not codes <= CAN_OVERRULE:
        raise NotAllowedError("cannot_overrule", codes=sorted(codes - CAN_OVERRULE))
    _review(connection, episode, [line], why)
    if line != playing:
        _put_in_place(connection, episode.version, playing, line)
    _lines_changed(connection, episode.version)


def _put_in_place(connection: Connection, version: UUID, old: UUID, new: UUID) -> None:
    connection.execute(
        text("""
            update playlist_item i set segment_version_id = s.id, first_sentence = 0,
              end_sentence = jsonb_array_length(s.sentences)
            from branch b, segment_version s
            where b.id = i.branch_id and b.listener_id is null and b.episode_version_id = :version
              and i.segment_version_id = :old and s.id = :new
        """),
        {"version": version, "old": old, "new": new},
    )
    update_ledger(connection, version)


# Checking an edited line


def _sources(
    connection: Connection, version: UUID, line: Segment
) -> tuple[tuple[Sentence, ...], dict[str, Source], dict[str, Idea]]:
    """The line in the form of the checks. A quote of a claim brings its conditions with it."""
    ideas = [idea for idea in read_ledger(connection, version) if idea.chapter is not None]
    by_quote: dict[str, Idea] = {}
    for idea in ideas:
        for claim in idea.all:
            by_quote.setdefault(str(claim.quote_id), idea)
    cited = list(dict.fromkeys(q for s in line.sentences for q in s.citations))
    whole = {quote for quote in cited if quote in by_quote}
    named = {
        f"c{n}": i for n, i in enumerate({by_quote[q].id: by_quote[q] for q in whole}.values())
    }
    names = {idea.id: name for name, idea in named.items()}
    # The quote of a condition comes with its claim. Any other quote stands for itself.
    along = {quote for idea in named.values() for quote in idea.quotes}
    query = """
        select q.id, substring(p.text from q.first + 1 for q.past - q.first) as quote, p.text,
          p.kind = 'table' and v.kind = 'pdf' as pdf_table, d.name
        from quote q join passage p on p.id = q.passage_id
        join document_version v on v.id = p.document_version_id
        join document d on d.id = v.document_id where q.id = any(:ids)
    """
    others = {"ids": [UUID(quote) for quote in cited if quote not in along]}
    sources = {name: idea.source for name, idea in named.items()}
    for row in connection.execute(text(query), others):
        sources[str(row.id)] = Source(row.text, row.name, row.quote, row.pdf_table)

    def cites(quotes: Sequence[str]) -> tuple[str, ...]:
        found = [names[by_quote[q].id] if q in whole else q for q in quotes]
        return tuple(dict.fromkeys(one for one in found if one in sources))

    sentences = tuple(Sentence(" ".join(s.words), cites(s.citations)) for s in line.sentences)
    return sentences, sources, named


def check_edited(payload: dict[str, Any]) -> Commit:
    """The job `check_line`: every check again, then the voice, then it takes its place."""
    version, new = UUID(payload["episode_version_id"]), UUID(payload["line"])
    with engine().connect() as connection:
        row = connection.execute(
            text("select written_by from line_edit where segment_version_id = :id"), {"id": new}
        ).one()
        segment = read_segments(connection, [new])[0]
        line, sources, named = _sources(connection, version, segment)
        used = [one.id for one in documents(connection, version)]
        known = names_in(making.passages(connection, used))
        say = respelled(connection, version)
        voices = making.master(connection, version).voices
        places = _places(connection, version)
        segments = _segments(connection, [*places, new])
        old = next((key for key in places if segments[key] == segments[new]), None)
        others = [key for key in places if key != old]
        rules = _only_here(connection, version, old, others) if old else set[UUID]()
    pronunciations = settings().pronunciations | say
    checked = check_line(line, sources, known, pronunciations)
    states = [named[name].id for name in stated(named, line)]
    problems = list(checked.problems)
    if lost := rules - set(states):
        problems.append(Problem(0, MUST_KEEP, str(len(lost))))
    suggestion = None
    if checked.problems:
        better = repair(line, checked.problems, sources)
        if better and not check_line(better, sources, known, pronunciations).problems:
            suggestion = better
    unknown: tuple[str, ...] = ()
    if not problems:
        try:
            voice = voices[segment.speaker_id]
            render(engine(), store(), segment, voice, say, fallback=payload.get("fallback", False))
        except RejectedError as error:
            if not error.words:
                raise
            unknown = error.words

    def commit(connection: Connection) -> None:
        if making.held(connection, payload, finished=True) is None:
            return
        chapter = places[old][0] if old else 0
        making.change_needs(
            connection,
            version,
            lambda needs: [n for n in needs if not ("line" in n and n["chapter"] == chapter)],
        )
        if unknown:
            need = {"kind": "words", "chapter": chapter, "words": list(unknown), "line": str(new)}
            making.change_needs(connection, version, lambda needs: [*needs, need])
            making.refresh(connection, version)
            return
        result = "needs_you" if problems else "passed"
        quotes = {name: idea.quotes for name, idea in named.items()}
        offered = suggestion_json(suggestion, {n: quotes.get(n, [n]) for n in sources})
        warnings = problems_json(problems, checked.warnings)
        save_check(connection, new, result, states, warnings, offered, row.written_by)
        newest = _edits(connection, version).get(segments[new])
        if problems or old is None or newest is None or newest.id != new:
            making.refresh(connection, version)
            return
        _put_in_place(connection, version, old, new)
        _lines_changed(connection, version)

    return commit
