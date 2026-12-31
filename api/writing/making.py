"""Where a podcast is on its way from choices to a finished episode (ES-06 section 8).

`go_on` looks at what is saved and queues what is missing. Every commit, answer and button calls it,
so there is one place that decides what comes next. Job keys keep it from queuing work twice.
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.documents.library import usable_versions
from api.models import contract
from api.models.settings import model
from api.playback.model import Item, Segment
from api.playback.playlist import read_items
from api.speech import audio_jobs
from api.speech import say as speech_rules
from api.speech.renders import respelled
from api.speech.settings import settings
from api.writing import claims, prompts
from api.writing.choices import choices
from api.writing.limits import Limits, limits, usable_words, used_by
from workers.queue import Commit, Handler, add_job

# Jobs may save in these. In `failed` and `stopped` nothing is saved.
ACTIVE = ("being_made", "needs_you")
# Trying again cannot help. Someone has to change a setting first.
AT_ONCE = (
    contract.CertificateError,
    contract.KeyRefusedError,
    contract.NoModelError,
    contract.SettingsError,
    contract.UnknownModelError,
)


class NotAllowedError(Exception):
    """The podcast is not in a state for this. The code says why."""

    def __init__(self, code: str, **detail: Any) -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class Wishes:
    documents: Sequence[UUID]
    takes_precedence: Sequence[UUID]
    goal: str
    persona: str
    template: str
    tone: str
    request: str | None
    voices: dict[str, str]
    minutes: int


@dataclass(frozen=True)
class Line:
    item: Item
    result: str | None  # from its check
    overruled: bool

    @property
    def segment(self) -> Segment:
        return self.item.segment

    @property
    def fine(self) -> bool:
        return self.result == "passed" or self.overruled


@dataclass(frozen=True)
class Chapter:
    number: int
    title: str
    lines: tuple[Line, ...]
    content: str  # changes with its lines, and with how their words are said
    duration_ms: int | None  # of the file for this content, if it is made

    @property
    def fine(self) -> bool:
        return bool(self.lines) and all(line.fine for line in self.lines)


def digest(content: Any) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


# Making one


def lengths(
    connection: Connection, owner: UUID, collection: UUID, documents: Sequence[UUID], persona: str
) -> Limits | None:
    """Before the plan, which finds claims that say the same. So the maximum is an estimate."""
    if not documents or not set(documents) <= set(usable_versions(connection, collection, owner)):
        raise NotAllowedError("document_not_ready")
    words = usable_words(passages(connection, documents))
    found = claims.read_claims(connection, documents)
    done, every = claims.progress(connection, documents)
    if not every or done < every:
        return limits(words)
    kinds = choices().personas[persona].kinds
    used = [claim for claim in found if used_by(kinds, claim.kind, claim.must_keep)]
    return limits(words, len(used), sum(claim.must_keep for claim in found))


def passages(connection: Connection, documents: Sequence[UUID]) -> list[str]:
    query = """
        select text from passage where document_version_id = any(:ids) and left_out is null
        order by document_version_id, position
    """
    return list(connection.execute(text(query), {"ids": list(documents)}).scalars())


def made_by() -> str:
    about = model().about()
    return f"{about.provider}:{about.model}, prompts {prompts.VERSION}"


def create(connection: Connection, owner: UUID, collection: UUID, wishes: Wishes) -> UUID:
    """Saves the choices and starts the work."""
    try:
        by = made_by()
    except (contract.NoModelError, contract.SettingsError):
        raise NotAllowedError("no_model") from None
    allowed = lengths(connection, owner, collection, wishes.documents, wishes.persona)
    if allowed is None:
        raise NotAllowedError("too_little_text")
    if wishes.minutes > allowed.maximum:
        raise NotAllowedError("too_long", maximum=allowed.maximum, reason=allowed.reason)
    episode = uuid4()
    connection.execute(
        text("insert into episode (id, collection_id, owner_id) values (:id, :collection, :owner)"),
        {"id": episode, "collection": collection, "owner": owner},
    )
    version = add_version(connection, episode, 1, wishes, by)
    go_on(connection, version)
    return version


def add_version(
    connection: Connection, episode: UUID, number: int, wishes: Wishes, by: str
) -> UUID:
    version = uuid4()
    connection.execute(
        text("""
            insert into episode_version (id, episode_id, number, title, sample)
            values (:id, :episode, :number, :title, :sample)
        """),
        {
            "id": version,
            "episode": episode,
            "number": number,
            "title": wishes.goal,  # until the plan has a better one
            "sample": json.dumps({"about": wishes.goal}),
        },
    )
    connection.execute(
        text("""
            insert into making (episode_version_id, goal, persona, template, tone, request,
              wanted_minutes, status, step, made_by)
            values (:id, :goal, :persona, :template, :tone, :request, :minutes, 'being_made',
              'claims', :by)
        """),
        {
            "id": version,
            "goal": wishes.goal,
            "persona": wishes.persona,
            "template": wishes.template,
            "tone": wishes.tone,
            "request": wishes.request,
            "minutes": wishes.minutes,
            "by": by,
        },
    )
    connection.execute(
        text("""
            insert into episode_document (episode_version_id, document_version_id, wins)
            values (:version, :document, :wins)
        """),
        [
            {"version": version, "document": one, "wins": one in wishes.takes_precedence}
            for one in dict.fromkeys(wishes.documents)
        ],
    )
    connection.execute(
        text("insert into branch (id, episode_version_id, voices) values (:id, :version, :voices)"),
        {"id": uuid4(), "version": version, "voices": json.dumps(wishes.voices)},
    )
    return version


# Reading what is saved


def lock(connection: Connection, version: UUID) -> Any:
    query = "select * from making where episode_version_id = :id for update"
    return connection.execute(text(query), {"id": version}).one()


def held(connection: Connection, payload: dict[str, Any], *, finished: bool = False) -> Any:
    """The first thing every job does when it saves: None if the podcast was stopped meanwhile.

    A job that belongs to an edited line may also save when the podcast is `finished`.
    """
    row = lock(connection, UUID(payload["episode_version_id"]))
    allowed = (*ACTIVE, "ready") if finished else ACTIVE
    return row if row.run == payload["run"] and row.status in allowed else None


def documents_of(connection: Connection, version: UUID) -> list[UUID]:
    query = """
        select document_version_id from episode_document where episode_version_id = :id
        order by document_version_id
    """
    return list(connection.execute(text(query), {"id": version}).scalars())


def master(connection: Connection, version: UUID) -> Any:
    query = "select id, voices from branch where episode_version_id = :id and listener_id is null"
    return connection.execute(text(query), {"id": version}).one()


def chapters(connection: Connection, version: UUID) -> list[Chapter]:
    who = {"id": version}
    branch = master(connection, version)
    items = read_items(connection, branch.id)
    ids = {"ids": [item.segment.id for item in items], "id": version}
    query = "select segment_version_id, result from line_check where segment_version_id = any(:ids)"
    results = {key: result for key, result in connection.execute(text(query), ids)}
    query = """
        select segment_version_id from line_review
        where episode_version_id = :id and overruled is not null
    """
    overruled = set(connection.execute(text(query), who).scalars())
    query = """
        select chapter, lines, duration_ms from chapter_audio
        where episode_version_id = :id and voices = cast(:voices as jsonb)
          and provider = any(:engines)
    """
    now = {"voices": json.dumps(branch.voices), "engines": audio_jobs.engines()}
    files = {
        (r.chapter, r.lines): r.duration_ms for r in connection.execute(text(query), who | now)
    }
    say = respelled(connection, version)
    query = "select number, title from chapter where episode_version_id = :id order by number"
    found: list[Chapter] = []
    for number, title in connection.execute(text(query), who).all():
        lines = tuple(
            Line(item, results.get(item.segment.id), item.segment.id in overruled)
            for item in items
            if item.chapter == number
        )
        content = _content([line.segment for line in lines], say)
        found.append(Chapter(number, title, lines, content, files.get((number, content))))
    return found


def _content(lines: Iterable[Segment], say: dict[str, str]) -> str:
    words = {speech_rules.core(w) for line in lines for s in line.sentences for w in s.words}
    used = {word: said for word, said in say.items() if word in words}
    return digest([[str(line.id) for line in lines], used])


# What comes next


def queue(
    connection: Connection, kind: str, version: UUID, run: int, key: str, **more: Any
) -> None:
    payload = {"episode_version_id": str(version), "run": run} | more
    # Just after the others, so that a chapter is voiced before the next one is written (EPI-013).
    delay = 0.001 if kind == "write_chapter" else 0
    add_job(connection, "background", kind, payload, key=key, delay=delay)


def go_on(connection: Connection, version: UUID) -> None:
    """Queues every step that can be done now, then says how the podcast stands."""
    row = lock(connection, version)
    if row.status not in (*ACTIVE, "ready"):
        return
    step, run = row.step, row.run
    if step == "claims":
        # A list, so that every document is started.
        read = [claims.queue_claims(connection, one) for one in documents_of(connection, version)]
        step = "plan" if all(read) else step
    if step == "plan" and not _need(row.needs, "rules_do_not_fit"):
        queue(connection, "plan_episode", version, run, f"plan:{version}:{run}")
    if step in ("chapters", "finish", "done"):
        step = _go_on_with_chapters(connection, version, row)
    _set_step(connection, version, step)
    refresh(connection, version)


def _go_on_with_chapters(connection: Connection, version: UUID, row: Any) -> str:
    run, now = row.run, chapters(connection, version)
    refused = {need["chapter"] for need in row.needs if need["kind"] == "model"}
    waiting = [one.number for one in now if not one.lines and one.number not in refused]
    if waiting and _earlier_parts_are_written(connection, version):
        key = f"write:{version}:{run}:{waiting[0]}"
        queue(connection, "write_chapter", version, run, key, chapter=waiting[0])
    if all(one.lines for one in now) and (after := _next_part(connection, version)):
        go_on(connection, after)
    for one in now:
        if one.fine and one.duration_ms is None:
            key = f"chapter:{settings().provider}:{version}:{one.number}:{one.content}:{run}"
            more = {"chapter": one.number, "lines": one.content}
            queue(connection, "chapter_audio", version, run, key, **more)
    for line in unchecked(connection, version):
        said = digest(respelled(connection, version))
        queue(connection, "check_line", version, run, f"line:{line}:{run}:{said}", line=str(line))
    if any(not one.fine or one.duration_ms is None for one in now):
        return "chapters"
    if row.step == "done":
        return "done"
    content = digest([one.content for one in now])
    queue(connection, "finish_episode", version, run, f"finish:{version}:{run}:{content}")
    return "finish"


def unchecked(connection: Connection, version: UUID) -> list[UUID]:
    """The newest wording of each line that a person has just edited, not checked yet."""
    query = """
        select e.segment_version_id from line_edit e
        join segment_version s on s.id = e.segment_version_id
        where e.episode_version_id = :id
          and not exists (select 1 from line_check c where c.segment_version_id = s.id)
          and not exists (select 1 from segment_version n
                          where n.segment_id = s.segment_id and n.number > s.number)
    """
    return list(connection.execute(text(query), {"id": version}).scalars())


def _part(connection: Connection, version: UUID) -> Any:
    query = """
        select e.series_id, e.part, e.id from episode e
        join episode_version v on v.episode_id = e.id where v.id = :id
    """
    return connection.execute(text(query), {"id": version}).one()


def _earlier_parts_are_written(connection: Connection, version: UUID) -> bool:
    query = """
        select 1 from episode e join episode_version v on v.episode_id = e.id
        join chapter c on c.episode_version_id = v.id
        join branch b on b.episode_version_id = v.id and b.listener_id is null
        where e.series_id = :series and e.part < :part and e.withdrawn_at is null
          and not exists (select 1 from playlist_item i
                          where i.branch_id = b.id and i.chapter = c.number)
        limit 1
    """
    part = _part(connection, version)
    if part.series_id is None:
        return True
    return (
        connection.execute(text(query), {"series": part.series_id, "part": part.part}).first()
        is None
    )


def _next_part(connection: Connection, version: UUID) -> UUID | None:
    query = """
        select v.id from episode e join episode_version v on v.episode_id = e.id
        where e.series_id = :series and e.part = :part order by v.number desc limit 1
    """
    part = _part(connection, version)
    after = {"series": part.series_id, "part": part.part + 1}
    return connection.execute(text(query), after).scalar_one_or_none()


def _set_step(connection: Connection, version: UUID, step: str) -> None:
    connection.execute(
        text("update making set step = :step where episode_version_id = :id"),
        {"id": version, "step": step},
    )


# What a person must do


def _need(needs: list[dict[str, Any]], kind: str) -> bool:
    return any(need["kind"] == kind for need in needs)


def change_needs(
    connection: Connection,
    version: UUID,
    change: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
) -> None:
    row = lock(connection, version)
    connection.execute(
        text("update making set needs = :needs where episode_version_id = :id"),
        {"id": version, "needs": json.dumps(change(row.needs))},
    )


COUNTED = ("conflict", "outline", "line")


def refresh(connection: Connection, version: UUID) -> None:
    """Counts what the tables can tell, and keeps the needs that only a job knows."""
    row = lock(connection, version)
    needs = [need for need in row.needs if need["kind"] not in COUNTED]
    if row.step == "outline":
        query = """
            select count(*) from conflict
            where episode_version_id = :id and must_keep and settled is null
        """
        if count := connection.execute(text(query), {"id": version}).scalar_one():
            needs.append({"kind": "conflict", "count": count})
        needs.append({"kind": "outline"})
    if row.step in ("chapters", "finish", "done"):
        lines = [line for one in chapters(connection, version) for line in one.lines]
        if count := sum(not line.fine for line in lines):
            needs.append({"kind": "line", "count": count})
    status = "needs_you" if needs else "ready" if row.step == "done" else "being_made"
    connection.execute(
        text("update making set needs = :needs, status = :status where episode_version_id = :id"),
        {"id": version, "needs": json.dumps(needs), "status": status},
    )


# Stopping, failing and going on


def stop(connection: Connection, version: UUID) -> None:
    """Whatever still runs belongs to an older run, so it cannot save."""
    if lock(connection, version).status not in ACTIVE:
        raise NotAllowedError("not_allowed")
    connection.execute(
        text("update making set status = 'stopped', run = run + 1 where episode_version_id = :id"),
        {"id": version},
    )


def carry_on(connection: Connection, version: UUID) -> None:
    """After a stop or a failure, or to ask the model again about a chapter it refused."""
    row = lock(connection, version)
    if row.status not in ("stopped", "failed") and not _need(row.needs, "model"):
        raise NotAllowedError("not_allowed")
    start_again(connection, version, drop=("failed", "model"))


def start_again(connection: Connection, version: UUID, drop: tuple[str, ...]) -> None:
    row = lock(connection, version)
    needs = [need for need in row.needs if need["kind"] not in drop]
    connection.execute(
        text("""
            update making set status = 'being_made', run = run + 1, needs = :needs
            where episode_version_id = :id
        """),
        {"id": version, "needs": json.dumps(needs)},
    )
    go_on(connection, version)


def fail(connection: Connection, version: UUID, why: str) -> None:
    connection.execute(
        text("""
            update making set status = 'failed', needs = needs || cast(:need as jsonb)
            where episode_version_id = :id
        """),
        {"id": version, "need": json.dumps([{"kind": "failed", "why": why}])},
    )


def fails_at_once(handler: Handler) -> Handler:
    """With a wrong key or a wrong setting, three more tries would only make the person wait."""

    def wrapped(payload: dict[str, Any]) -> Commit:
        try:
            return handler(payload)
        except AT_ONCE as error:
            why = type(error).__name__

        def commit(connection: Connection) -> None:
            if held(connection, payload, finished=True):
                fail(connection, UUID(payload["episode_version_id"]), why)

        return commit

    return wrapped


def save_pronunciation(
    connection: Connection, collection: UUID, owner: UUID, word: str, say: str
) -> None:
    """Only lines with this word are voiced again, in every podcast that waits for it."""
    connection.execute(
        text("""
            insert into pronunciation (collection_id, word, say, added_by)
            values (:collection, :word, :say, :owner)
            on conflict (collection_id, word) do update set say = excluded.say,
              added_by = excluded.added_by
        """),
        {"collection": collection, "word": word, "say": say, "owner": owner},
    )
    query = """
        select m.episode_version_id from making m
        join episode_version v on v.id = m.episode_version_id and v.published_at is null
        join episode e on e.id = v.episode_id
        where e.collection_id = :id and m.step in ('chapters', 'finish', 'done') order by 1
    """

    def known(needs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        left: list[dict[str, Any]] = []
        for need in needs:
            words = [one for one in need.get("words", []) if one != word]
            if need["kind"] != "words":
                left.append(need)
            elif words:
                left.append(need | {"words": words})
        return left

    for version in connection.execute(text(query), {"id": collection}).scalars().all():
        change_needs(connection, version, known)
        go_on(connection, version)


def look(connection: Connection, version: UUID) -> Any:
    """How it stands. Whoever looks also finds a job that used up its tries, and missing audio."""
    row = lock(connection, version)
    if row.status in (*ACTIVE, "ready"):
        if why := _gave_up(connection, version, row):
            fail(connection, version, why)
        elif row.status == "ready" and not _published(connection, version):
            # For example, another engine was set since.
            go_on(connection, version)
        row = lock(connection, version)
    return row


def _published(connection: Connection, version: UUID) -> bool:
    query = "select published_at is not null from episode_version where id = :id"
    return connection.execute(text(query), {"id": version}).scalar_one()


def _gave_up(connection: Connection, version: UUID, row: Any) -> str | None:
    query = """
        select error from job j where state = 'failed' and payload ->> 'episode_version_id' = :id
          and (payload ->> 'run')::int = :run
          -- The fallback engine has taken this one over.
          and not exists (select 1 from job n where n.key = 'fallback:' || j.id)
        order by finished_at desc limit 1
    """
    found = connection.execute(text(query), {"id": str(version), "run": row.run}).scalar()
    if found or row.step != "claims":
        return found
    # A batch of claims belongs to a document, so its job does not know the podcast.
    query = """
        select j.error from episode_document d
        join extraction x on x.document_version_id = d.document_version_id and x.waiting > 0
        join job j on j.key like 'claims:' || x.id || ':%' and j.state = 'failed'
        where d.episode_version_id = :id and not exists (
          select 1 from job n where n.key like split_part(j.key, '#', 1) || '#%'
            and n.created_at > j.created_at)
        limit 1
    """
    return connection.execute(text(query), {"id": version}).scalar()


def _claims_are_read(connection: Connection, document: UUID) -> None:
    """A document can be in several podcasts. Each one that waits for it goes on."""
    query = """
        select m.episode_version_id from making m
        join episode_document d on d.episode_version_id = m.episode_version_id
        where d.document_version_id = :id and m.step = 'claims' order by 1
    """
    for version in connection.execute(text(query), {"id": document}).scalars().all():
        go_on(connection, version)


claims.WHEN_READ.append(_claims_are_read)
