"""The job that writes one chapter: lines, checks, the ledger, and one commit (ES-06 section 6)."""

import json
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from itertools import takewhile
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import Connection, text

from api.database import engine
from api.models.ask import ask
from api.models.contract import RefusedError
from api.models.fake import REPLIES
from api.playback.answers import save_segments
from api.playback.model import Segment
from api.playback.model import Sentence as Spoken
from api.playback.order_keys import keys_between
from api.speech.renders import respelled
from api.speech.settings import settings
from api.writing import making, prompts
from api.writing.checks import Problem, Sentence, Settled, names_in, settle
from api.writing.choices import choices
from api.writing.compare import content_words
from api.writing.ledger import Idea, read_ledger
from api.writing.outline import MINUTES_PER_CLAIM
from workers.queue import Commit

LONGEST_LINE = 65  # words
ENOUGH = 0.8  # of the words that were asked for
RECAP = 3
LINES_BEFORE = 3
# Each line needs its own call to the judge, so several go at once.
CALLS_AT_ONCE = 4
OPENING = "This is an AI-generated episode, made from the documents listed with it."
FIXED = "fixed"  # in line_check.checked_by: our own line, which nobody may change
NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()

Speaker = Literal["host_a", "host_b"]


class SentenceReply(BaseModel):
    text: str
    claims: list[str] = []


class LineReply(BaseModel):
    speaker: Speaker
    sentences: list[SentenceReply]


class ChapterReply(BaseModel):
    lines: list[LineReply]


@dataclass(frozen=True)
class Draft:
    speaker: str
    line: tuple[Sentence, ...]

    @property
    def words(self) -> int:
        return sum(len(sentence.text.split()) for sentence in self.line)


@dataclass(frozen=True)
class Written:
    speaker: str
    settled: Settled

    @property
    def draft(self) -> Draft:
        return Draft(self.speaker, self.settled.line)


@dataclass(frozen=True)
class Task:
    """What one chapter needs, read from the database."""

    row: Any
    number: int
    titles: dict[int, str]  # by chapter number. A removed chapter leaves a gap
    own: dict[str, Idea]  # by the short names that the model sees
    recap: dict[str, Idea]
    disagree: dict[str, str]
    before: list[dict[str, str]]
    names: frozenset[str]  # proper names in the documents
    say: dict[str, str]
    words: int
    series: tuple[int, int]  # this part, and how many there are

    @property
    def ideas(self) -> dict[str, Idea]:
        return self.own | self.recap


def write_chapter(payload: dict[str, Any]) -> Commit:
    version = UUID(payload["episode_version_id"])
    with engine().connect() as connection:
        if not _may_write(connection, version):
            return lambda _: None
        task = read_task(connection, version, payload["chapter"])
    try:
        written = write(task)
    except RefusedError:
        return partial(_ask_a_person, payload)
    kept = [one for one in written if one.settled.result != "cut"]
    if not any(task.own.keys() & set(_cited(one.settled.line)) for one in kept):
        return partial(_ask_a_person, payload)

    def commit(connection: Connection) -> None:
        if making.held(connection, payload) is None or _is_written(connection, version, task):
            return
        _save(connection, version, task, written)
        making.go_on(connection, version)

    return commit


def _may_write(connection: Connection, version: UUID) -> bool:
    """Nothing is written before a person approves the outline, whoever queued the job."""
    query = """
        select 1 from making m join approval a on a.episode_version_id = m.episode_version_id
        where m.episode_version_id = :id and m.step = 'chapters' and a.kind = 'outline' limit 1
    """
    return connection.execute(text(query), {"id": version}).first() is not None


def _ask_a_person(payload: dict[str, Any], connection: Connection) -> None:
    """The model would not work on this chapter. The others go on."""
    version = UUID(payload["episode_version_id"])
    if making.held(connection, payload) is None:
        return
    need = {"kind": "model", "chapter": payload["chapter"]}
    making.change_needs(connection, version, lambda needs: [*needs, need])
    making.go_on(connection, version)


def read_task(connection: Connection, version: UUID, number: int) -> Task:
    query = "select * from making where episode_version_id = :id"
    row = connection.execute(text(query), {"id": version}).one()
    chapters = making.chapters(connection, version)
    ideas = read_ledger(connection, version)
    own = {f"c{n}": i for n, i in enumerate((i for i in ideas if i.chapter == number), 1)}
    recap: list[Idea] = []
    if number > 1 and number == chapters[-1].number:
        # One from each of the earlier chapters, spread over the episode. Rules come first.
        earlier = [
            max((i for i in ideas if i.chapter == n), key=lambda i: i.must_keep)
            for n in range(1, number)
            if any(i.chapter == n for i in ideas)
        ]
        recap = earlier[:: max(1, -(-len(earlier) // RECAP))][:RECAP]
    short = {idea.id: name for name, idea in own.items()}
    query = """
        select claim_a, claim_b from conflict
        where episode_version_id = :id and coalesce(settled, 'both') = 'both'
    """
    disagree: dict[str, str] = {}
    for a, b in connection.execute(text(query), {"id": version}):
        if a in short and b in short:
            disagree |= {short[a]: short[b], short[b]: short[a]}
    earlier_lines = [line for one in chapters if one.number < number for line in one.lines]
    query = """
        select e.part, (select count(*) from episode o where o.series_id = e.series_id)
        from episode e join episode_version v on v.episode_id = e.id where v.id = :id
    """
    part, parts = connection.execute(text(query), {"id": version}).one()
    minutes = len(own) * MINUTES_PER_CLAIM
    return Task(
        row,
        number,
        {one.number: one.title for one in chapters},
        own,
        {f"r{n}": idea for n, idea in enumerate(recap, 1)},
        disagree,
        [
            {
                "speaker": line.segment.speaker_id,
                "text": " ".join(w for s in line.segment.sentences for w in s.words),
            }
            for line in earlier_lines[-LINES_BEFORE:]
        ],
        names_in(making.passages(connection, making.documents_of(connection, version))),
        settings().pronunciations | respelled(connection, version),
        round(minutes * settings().words_a_minute),
        (part, parts),
    )


def write(task: Task) -> list[Written]:
    """Everything that is slow. Nothing is saved, so it can be done again."""
    written = _settle_all(task, _ask(task, task.words))
    # A rule that no line states is asked for once more. So are other claims, if it is too short.
    missing = _missing(task, written)
    words = sum(one.draft.words for one in written if one.settled.result != "cut")
    wanted = missing if words < ENOUGH * task.words else [n for n in missing if _rule(task, n)]
    if wanted:
        size = max(round(task.words - words), 20 * len(wanted))
        drafts = _ask(task, size, only=wanted, after=[one.draft for one in written])
        written = _add(written, _settle_all(task, drafts, written))
    # Then its own words are tried. They pass the same checks, or a person is asked.
    for name in [name for name in _missing(task, written) if _rule(task, name)]:
        draft = Draft("host_a", (Sentence(task.own[name].claim.statement, (name,)),))
        written = _add(written, _settle_all(task, [draft], written))
    return written


def _rule(task: Task, name: str) -> bool:
    return task.own[name].must_keep


def _ask(
    task: Task, words: int, only: Sequence[str] = (), after: Sequence[Draft] = ()
) -> list[Draft]:
    chosen, row = choices(), task.row
    persona = chosen.personas[row.persona]
    before = [{"speaker": one.speaker, "text": " ".join(s.text for s in one.line)} for one in after]
    data = {
        "title": task.titles[task.number],
        "goal": row.goal,
        "format": chosen.formats[row.template].shape,
        "tone": chosen.tones[row.tone].words,
        "vocabulary": persona.words,
        "second_host_asks": persona.asks,
        "request": row.request,
        "words": words,
        "claims": [_shown(task, name) for name in (only or task.own)],
        "recap": [_shown(task, name) for name in (() if only else task.recap)],
        "chapters": list(task.titles.values()),
        "number": task.number,
        "first": task.number == 1,
        "last": task.number == max(task.titles),
        "before": [*task.before, *before][-LINES_BEFORE:],
        "only": list(only),
    }
    reply = ask("chapter", prompts.CHAPTER, data, ChapterReply)
    drafts: list[Draft] = []
    for line in reply.lines:
        sentences = [Sentence(" ".join(s.text.split()), tuple(s.claims)) for s in line.sentences]
        drafts += split(Draft(line.speaker, tuple(s for s in sentences if s.text)))
    return drafts


def _shown(task: Task, name: str) -> dict[str, Any]:
    idea = task.ideas[name]
    shown = {
        "id": name,
        "statement": idea.claim.statement,
        "quote": idea.claim.quote,
        "conditions": [one.text for one in idea.claim.conditions],
        "must_keep": idea.must_keep,
        "document": idea.claim.document,
    }
    return shown | ({"disagrees_with": task.disagree[name]} if name in task.disagree else {})


def split(draft: Draft) -> list[Draft]:
    """Between sentences, so that a line is not much longer than 25 seconds."""
    parts: list[Draft] = []
    for sentence in draft.line:
        if parts and parts[-1].words + len(sentence.text.split()) <= LONGEST_LINE:
            parts[-1] = Draft(draft.speaker, (*parts[-1].line, sentence))
        else:
            parts.append(Draft(draft.speaker, (sentence,)))
    return parts


def _settle_all(
    task: Task, drafts: Sequence[Draft], before: Sequence[Written] = ()
) -> list[Written]:
    sources = {name: idea.source for name, idea in task.ideas.items()}
    others = [set(stated(task.own, one.settled.line)) for one in _kept(before)]
    states = [set(stated(task.own, one.line)) for one in drafts]

    def settled(number: int) -> Written:
        elsewhere = set[str]().union(*others, *states[:number], *states[number + 1 :])
        draft = drafts[number]
        done = settle(draft.line, sources, task.names, task.say, frozenset(elsewhere))
        return Written(draft.speaker, done)

    with ThreadPoolExecutor(CALLS_AT_ONCE) as pool:
        return list(pool.map(settled, range(len(drafts))))


def _kept(written: Iterable[Written]) -> list[Written]:
    return [one for one in written if one.settled.result != "cut"]


def _cited(line: Iterable[Sentence]) -> list[str]:
    return list(dict.fromkeys(name for sentence in line for name in sentence.cites))


def stated(ideas: Mapping[str, Idea], line: Iterable[Sentence]) -> list[str]:
    """The claims that it says something about. Naming the ID alone is not enough."""
    line = list(line)
    return [
        name
        for name in _cited(line)
        if name in ideas
        and content_words(ideas[name].claim.statement)
        & content_words(" ".join(s.text for s in line if name in s.cites))
    ]


def _missing(task: Task, written: Sequence[Written]) -> list[str]:
    there = {name for one in _kept(written) for name in stated(task.own, one.settled.line)}
    return [name for name in task.own if name not in there]


def _add(written: Sequence[Written], more: Sequence[Written]) -> list[Written]:
    """Before the closing words of the chapter, if it has any."""
    closing = list(
        takewhile(lambda one: not any(s.cites for s in one.settled.line), reversed(written))
    )
    at = len(written) - len(closing[:1])
    return [*written[:at], *more, *written[at:]]


# Saving


def _is_written(connection: Connection, version: UUID, task: Task) -> bool:
    now = making.chapters(connection, version)
    return any(one.number == task.number and one.lines for one in now)


def segment(speaker: str, line: Sequence[Sentence], ideas: Mapping[str, Idea]) -> Segment:
    sentences = (
        Spoken(
            f"s{number}",
            tuple(sentence.text.split()),
            tuple(dict.fromkeys(q for name in sentence.cites for q in ideas[name].quotes)),
        )
        for number, sentence in enumerate(line, 1)
    )
    return Segment(uuid4(), speaker, "script", tuple(sentences))


def opening(series: tuple[int, int]) -> tuple[Sentence, ...]:
    part, parts = series
    if parts < 2:
        return (Sentence(OPENING),)

    def said(number: int) -> str:
        return NUMBERS[number] if number < len(NUMBERS) else str(number)

    return Sentence(OPENING), Sentence(f"This is part {said(part)} of {said(parts)}.")


def problems_json(problems: Iterable[Problem], warnings: Iterable[Problem]) -> str:
    def row(one: Problem, warning: bool) -> dict[str, Any]:
        place = {"sentence": f"s{one.sentence + 1}", "code": one.code, "detail": one.detail}
        return place | ({"warning": True} if warning else {})

    return json.dumps([*(row(p, False) for p in problems), *(row(w, True) for w in warnings)])


def suggestion_json(
    line: Sequence[Sentence] | None, quotes: Mapping[str, Sequence[str]]
) -> str | None:
    """In the form in which an edit is sent, so that it can be taken as it is."""
    if line is None:
        return None
    return json.dumps(
        [{"text": s.text, "citations": [q for name in s.cites for q in quotes[name]]} for s in line]
    )


def save_check(
    connection: Connection,
    line: UUID,
    result: str,
    claims: Iterable[UUID],
    problems: str = "[]",
    suggestion: str | None = None,
    written_by: UUID | None = None,
    checked_by: str | None = None,
) -> None:
    connection.execute(
        text("""
            insert into line_check (segment_version_id, result, claim_ids, problems, suggestion,
              written_by, checked_by)
            values (:line, :result, :claims, :problems, :suggestion, :written_by, :checked_by)
        """),
        {
            "line": line,
            "result": result,
            "claims": list(claims),
            "problems": problems,
            "suggestion": suggestion,
            "written_by": written_by,
            "checked_by": checked_by or making.made_by(),
        },
    )


def _save(connection: Connection, version: UUID, task: Task, written: Sequence[Written]) -> None:
    ideas = task.ideas
    rows: list[Segment] = []
    if task.number == 1:
        first = segment("host_a", opening(task.series), {})
        save_segments(connection, [first])
        save_check(connection, first.id, "passed", [], checked_by=FIXED)
        rows.append(first)
    for one in written:
        done = one.settled
        # A line that is cut can name a claim that does not exist. That may be why it was cut.
        known = [Sentence(s.text, tuple(n for n in s.cites if n in ideas)) for s in done.line]
        line = segment(one.speaker, known, ideas)
        save_segments(connection, [line])
        problems = problems_json(done.checked.problems, done.checked.warnings)
        if done.result == "cut":
            codes = ", ".join(dict.fromkeys(p.code for p in done.checked.problems)) or "repeated"
            cut(connection, version, line.id, task.number, codes)
            continue
        claims = [ideas[name].id for name in stated(ideas, done.line)]
        suggestion = suggestion_json(done.suggestion, {n: i.quotes for n, i in ideas.items()})
        save_check(connection, line.id, done.result, claims, problems, suggestion)
        rows.append(line)
    _append(connection, version, task.number, rows)
    update_ledger(connection, version)


def cut(
    connection: Connection,
    version: UUID,
    line: UUID,
    chapter: int,
    why: str,
    by: UUID | None = None,
) -> None:
    connection.execute(
        text("""
            insert into cut_line (episode_version_id, segment_version_id, chapter, cut_by, why)
            values (:version, :line, :chapter, :by, :why)
        """),
        {"version": version, "line": line, "chapter": chapter, "by": by, "why": why},
    )


def _append(connection: Connection, version: UUID, chapter: int, lines: Sequence[Segment]) -> None:
    """After the earlier chapters and before later ones, if a refused chapter is written late."""
    branch = making.master(connection, version).id
    query = """
        select max(order_key) filter (where chapter < :chapter),
          min(order_key) filter (where chapter > :chapter)
        from playlist_item where branch_id = :branch
    """
    here = {"branch": branch, "chapter": chapter}
    before, after = connection.execute(text(query), here).one()
    connection.execute(
        text("""
            insert into playlist_item (id, branch_id, episode_version_id, order_key, chapter,
              segment_version_id, first_sentence, end_sentence)
            values (:id, :branch, :version, :key, :chapter, :line, 0, :end)
        """),
        [
            here
            | {"id": uuid4(), "version": version, "key": key, "line": line.id}
            | {"end": len(line.sentences)}
            for key, line in zip(keys_between(before, after, len(lines)), lines, strict=True)
        ],
    )


def update_ledger(connection: Connection, version: UUID) -> None:
    """The line that explains each claim: the first in the claim's own chapter that states it."""
    connection.execute(
        text("""
            update planned_claim p set used_in = (
              select i.segment_version_id from playlist_item i
              join branch b on b.id = i.branch_id and b.listener_id is null
              join line_check c on c.segment_version_id = i.segment_version_id
              where b.episode_version_id = p.episode_version_id and i.chapter = p.chapter
                and p.claim_id = any(c.claim_ids)
              order by i.order_key limit 1)
            where p.episode_version_id = :id and p.same_as is null
        """),
        {"id": version},
    )


# The fake model

LINKS = (
    "What do the documents say next?",
    "Let us go to the next point.",
    "Can you say that one slowly?",
    "And what follows from there?",
    "Good, here is the next one.",
    "Let us stay with this for a moment.",
)


def _fake(data: dict[str, Any]) -> dict[str, Any]:
    """Reads the claims out, with links between them until the chapter has its length."""
    lines: list[dict[str, Any]] = []
    claims: list[dict[str, Any]] = data["claims"]
    size = data["words"] / max(1, len(claims))
    link: int = data["number"]
    for claim in claims:
        said: list[str] = [claim["statement"]]
        conditions: list[str] = claim["conditions"]
        said += [f"This applies too: {one}." for one in conditions if one not in said[0]]
        asks: list[str] = []
        while sum(len(one.split()) for one in [*said, *asks]) < size:
            asks.append(LINKS[link % len(LINKS)])
            link += 1
        half = (len(asks) + 1) // 2
        if asks[:half]:
            lines.append({"speaker": "host_b", "sentences": [{"text": one} for one in asks[:half]]})
        sentences: list[dict[str, Any]] = [{"text": one, "claims": [claim["id"]]} for one in said]
        # The words after a claim are its host's own, so that lines are not very short.
        sentences += [{"text": one} for one in asks[half:]]
        lines.append({"speaker": "host_a", "sentences": sentences})
    return {"lines": lines}


REPLIES["chapter"] = _fake
