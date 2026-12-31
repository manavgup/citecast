"""The player's calls (ES-02 section 8, ES-01 section 7)."""

import json
from functools import lru_cache
from typing import Annotated, Any, Literal, NoReturn
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, text

from api.access.sign_in import COOKIE, Listener, find_listener
from api.database import engine
from api.playback import answers, branches, events, operations, questions, sources
from api.playback.model import Position
from api.playback.positions import find
from api.questions import clips
from api.review.approvals import label
from api.speech.audio_jobs import progress, queue_voices
from api.speech.catalogue import offered
from api.speech.hear import LONGEST_BYTES, can_hear
from api.speech.settings import settings
from api.storage import store

router = APIRouter()
# Browsers that forget who they are would otherwise add a row on every visit.
MOST_DEVICES = 20


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Place(Strict):
    segment_version_id: UUID
    sentence_id: str = Field(max_length=50)
    word: int = Field(ge=0, le=10_000)

    def position(self) -> Position:
        return Position(self.segment_version_id, self.sentence_id, self.word)


def _storable(value: str) -> str:
    """PostgreSQL cannot hold a zero character, and half a surrogate pair is not text."""
    value.encode()
    if "\0" in value:
        raise ValueError
    return value


class Ask(Strict):
    request_id: UUID
    branch_version: int
    input: Literal["text", "voice"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    anchor: Place
    parent_question_id: UUID | None = None


class Voices(Strict):
    branch_version: int
    voices: dict[str, str] = Field(min_length=1, max_length=4)


class Progress(Strict):
    position: Place
    percent: int = Field(ge=0, le=100)
    device_id: UUID


def refuse(error: Exception) -> NoReturn:
    match error:
        case branches.StaleBranchError():
            detail = {"code": "stale_branch", "version": error.version}
            raise HTTPException(409, detail) from None
        case questions.RequestIdReusedError():
            raise HTTPException(422, {"code": "request_id_reused"}) from None
        case operations.AnchorNotFoundError() | operations.ParentNotFoundError():
            raise HTTPException(409, {"code": "anchor_not_found"}) from None
        case operations.HasFollowupsError():
            detail = {"code": "has_followups", "count": error.count}
            raise HTTPException(409, detail) from None
        case questions.TooManyWaitingError():
            raise HTTPException(429, {"code": "too_many_waiting"}) from None
        case questions.RefusedError():
            status = 429 if error.code == "too_many_questions" else 409
            raise HTTPException(status, {"code": error.code}) from None
        case questions.NotAllowedError():
            raise HTTPException(409, {"code": "not_allowed", "state": error.state}) from None
        case branches.NotFoundError():
            raise HTTPException(404, {"code": "not_found"}) from None
        case _:
            raise error


REFUSALS = (
    branches.StaleBranchError,
    branches.NotFoundError,
    questions.RequestIdReusedError,
    questions.NotAllowedError,
    questions.RefusedError,
    questions.TooManyWaitingError,
    operations.AnchorNotFoundError,
    operations.ParentNotFoundError,
    operations.HasFollowupsError,
)


@lru_cache(maxsize=2000)
def _timings(ref: str) -> list[dict[str, Any]]:
    """The file is named after its content, so it can be kept in memory."""
    return json.loads(store().read(ref))["sentences"]


def renders_of(
    connection: Connection,
    segments: dict[UUID, str],
    voices: dict[str, str],
    listener: UUID,
    engine_used: str | None = None,
) -> dict[UUID, dict[str, Any]]:
    """Finished audio for each line of one chapter or answer: in the chosen voice if it is ready,
    or else another. All lines come from one engine if they can, because the same voice sounds
    different in another. engine_used is the engine of the chapter's own file, whose times differ.
    """
    rows = connection.execute(
        text("""
            select id, segment_version_id, voice, provider, file_ref, timings_ref, duration_ms
            from audio_render where segment_version_id = any(:ids) and state = 'finished'
            order by created_at
        """),
        {"ids": list(segments)},
    ).all()
    ready: dict[str, set[UUID]] = {}
    for row in rows:
        if row.voice == voices.get(segments[row.segment_version_id]):
            ready.setdefault(row.provider, set()).add(row.segment_version_id)
    whole = [name for name, lines in ready.items() if len(lines) == len(segments)]
    if engine_used is None:
        usual = settings().provider
        engine_used = usual if usual in whole or not whole else whole[-1]
    best: dict[UUID, Any] = {}
    for row in rows:
        chosen = best.get(row.segment_version_id)
        wanted = (voices.get(segments[row.segment_version_id]), engine_used)
        if chosen is None or _score(row, wanted) >= _score(chosen, wanted):
            best[row.segment_version_id] = row
    return {
        key: {
            "id": row.id,
            "url": store().address(row.file_ref, listener),
            "voice": row.voice,
            "duration_ms": row.duration_ms,
            "sentences": _timings(row.timings_ref),
        }
        for key, row in best.items()
    }


def _score(row: Any, wanted: tuple[str | None, str]) -> tuple[bool, bool]:
    return row.voice == wanted[0], row.provider == wanted[1]


@router.get("/episodes")
def episodes(listener: Listener) -> dict[str, Any]:
    """The newest version of each episode that this person may hear. The library comes in M10."""
    query = """
        select distinct on (v.episode_id) v.id, v.title, v.sample ->> 'about' as about,
          (select count(*) from chapter c where c.episode_version_id = v.id) as chapters,
          (select sum(one.duration_ms) from (
             select distinct on (a.chapter) a.duration_ms from chapter_audio a join branch m
               on m.episode_version_id = v.id and m.listener_id is null
             where a.episode_version_id = v.id and a.voices = m.voices
             order by a.chapter, a.provider = :provider desc, a.created_at desc
           ) one) as duration_ms,
          (select p.percent from branch b join listening_progress p on p.branch_id = b.id
           where b.episode_version_id = v.id and b.listener_id = :listener
           order by p.saved_at desc limit 1) as percent
        from episode_version v where may_hear(v.id, :listener)
        order by v.episode_id, v.number desc
    """
    with engine().connect() as connection:
        rows = (
            connection.execute(text(query), {"listener": listener, "provider": settings().provider})
            .mappings()
            .all()
        )
        found: list[dict[str, Any]] = [
            dict(row) | {"label": label(connection, row["id"])} for row in rows
        ]
    return {"episodes": sorted(found, key=lambda row: str(row["title"]))}


@router.get("/episode-versions/{version}/audio")
def audio_progress(version: UUID, listener: Listener) -> dict[str, Any]:
    """Which chapters are ready, and which need a person. No screen shows it yet."""
    query = """
        select 1 from episode_version v left join episode e on e.id = v.episode_id
        where v.id = :id and (e.id is null or e.owner_id = :person or may_hear(v.id, :person))
    """
    with engine().connect() as connection:
        mine = connection.execute(text(query), {"id": version, "person": listener}).first()
        found = progress(connection, version) if mine else None
    if found is None:
        raise HTTPException(404, {"code": "not_found"})
    return found


@router.post("/episode-versions/{version}/branch")
def open_branch(version: UUID, listener: Listener) -> dict[str, UUID]:
    try:
        with engine().begin() as connection:
            return {"branch_id": branches.open_branch(connection, version, listener)}
    except REFUSALS as error:
        refuse(error)


@router.get("/branches/{branch}/playlist")
def playlist(branch: UUID, listener: Listener) -> dict[str, Any]:
    try:
        with engine().begin() as connection:
            branches.own_branch(connection, branch, listener)
            questions.give_up_stuck(connection, branch)
        # One picture of the database, so the version always matches the items.
        with engine().connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            return _playlist(connection, branch, listener)
    except REFUSALS as error:
        refuse(error)


def _playlist(connection: Connection, branch: UUID, listener: UUID) -> dict[str, Any]:
    row = branches.own_branch(connection, branch, listener)
    return playlist_of(connection, row, listener)


def playlist_of(connection: Connection, row: Any, listener: UUID) -> dict[str, Any]:
    """Also for the preview of a master. The caller has checked that this person may open it."""
    branch = row.id
    version = {"id": row.episode_version_id}
    episode = connection.execute(
        text("select title, sample from episode_version where id = :id"), version
    ).one()
    chapters = connection.execute(
        text("""
            select c.number, c.title, a.file_ref, a.starts, a.provider from chapter c
            left join lateral (
              select * from chapter_audio a where a.episode_version_id = c.episode_version_id
                and a.chapter = c.number and a.voices = cast(:voices as jsonb)
              order by a.provider = :provider desc, a.created_at desc limit 1) a on true
            where c.episode_version_id = :id order by c.number
        """),
        version | {"voices": json.dumps(row.voices), "provider": settings().provider},
    ).all()
    # Only reported. This copy, its questions and its place stay as they are (BRN-016).
    newer = connection.execute(
        text("""
            select n.id from episode_version v
            join episode_version n on n.episode_id = v.episode_id and n.number > v.number
            where v.id = :id and may_hear(n.id, :listener) order by n.number desc limit 1
        """),
        version | {"listener": listener},
    ).scalar_one_or_none()
    content = branches.read_playlist(connection, branch)
    files = {chapter.number: chapter.provider for chapter in chapters}
    parts: dict[tuple[int, UUID | None], dict[UUID, str]] = {}
    for item in content.items:
        part = parts.setdefault((item.chapter, item.question_id), {})
        part[item.segment.id] = item.segment.speaker_id
    renders: dict[UUID, dict[str, Any]] = {}
    for (number, question), lines in parts.items():
        used = files[number] if question is None else None
        renders |= renders_of(connection, lines, row.voices, listener, used)
    # A hand-written sample has its passages in the row, by a name. All others cite quotes by ID.
    made_from = (
        {}
        if "sources" in episode.sample
        else sources.quoted(
            connection,
            (c for item in content.items for s in item.segment.sentences for c in s.citations),
        )
    )
    asked = connection.execute(
        text("select * from question where branch_id = :id order by created_at, id"),
        {"id": branch},
    ).all()
    return {
        "branch_id": branch,
        "version": row.version,
        "episode_version_id": row.episode_version_id,
        "newer_version_id": newer,
        "title": episode.title,
        "about": episode.sample.get("about", ""),
        "label": label(connection, row.episode_version_id),
        "made_from_documents": "sources" not in episode.sample,
        "asking": questions.asking(connection, row.episode_version_id),
        "voice": can_hear(),
        "test_model": sources.by_test_model(connection, row.episode_version_id),
        "chapters": [
            {
                "number": chapter.number,
                "title": chapter.title,
                "audio": {
                    "url": store().address(chapter.file_ref, listener),
                    "starts": chapter.starts,
                }
                if chapter.file_ref
                else None,
            }
            for chapter in chapters
        ],
        "voices": row.voices,
        "items": [
            {
                "id": item.id,
                "segment_version_id": item.segment.id,
                "speaker_id": item.segment.speaker_id,
                "origin": item.segment.origin,
                "chapter": item.chapter,
                "sentences": [item.first, item.end],
                "question_id": item.question_id,
                "reviewed": item.question_id is None,
                "render": renders.get(item.segment.id),
            }
            for item in content.items
        ],
        "segments": {
            str(item.segment.id): [
                {"id": s.id, "words": s.words, "citations": s.citations}
                for s in item.segment.sentences
            ]
            for item in content.items
        },
        "passages": {
            passage["id"]: passage | {"source": source["title"], "url": source.get("url")}
            for source in episode.sample.get("sources", [])
            for passage in source["passages"]
        }
        | made_from,
        "suggestions": [
            answer["asks"][0]
            for answer in episode.sample.get("answers", [])
            if answer.get("suggest")
        ],
        "questions": [_question(connection, one, row.voices, listener) for one in asked],
    }


def _question(
    connection: Connection, row: Any, voices: dict[str, str], listener: UUID
) -> dict[str, Any]:
    result = dict(row.result or {})
    lines = result.pop("lines", [])
    say: list[dict[str, Any]] = []
    if lines:
        found = answers.read_segments(connection, [UUID(key) for key in lines])
        renders = renders_of(connection, {s.id: s.speaker_id for s in found}, voices, listener)
        say = [
            {"speaker_id": s.speaker_id, "text": " ".join(w for x in s.sentences for w in x.words)}
            | {"render": renders.get(s.id)}
            for s in found
        ]
    return {
        "question_id": row.id,
        "state": row.state,
        "step": row.step if row.state == "preparing" else None,
        "text": row.text,
        "input": row.input,
        "parent_question_id": row.parent_question_id,
        "anchor": {
            "segment_version_id": row.anchor_segment_version_id,
            "sentence_id": row.anchor_sentence_id,
            "word": row.anchor_word,
        },
        "created_at": row.created_at,
        "result": result,
        "say": say,
    }


@router.get("/branches/{branch}/events")
def follow(
    request: Request,
    branch: UUID,
    listener: Listener,
    seen: int = 0,
    last_event_id: Annotated[int | None, Header()] = None,
) -> StreamingResponse:
    """The browser sends the last event it had by itself when it connects again."""
    try:
        with engine().connect() as connection:
            branches.own_branch(connection, branch, listener)
    except REFUSALS as error:
        refuse(error)
    version = last_event_id if last_event_id is not None else seen
    return StreamingResponse(
        events.stream(
            branch,
            listener,
            version,
            lambda: find_listener(request.cookies.get(COOKIE)) == listener,
        ),
        media_type="text/event-stream",
        # Without no-transform, a proxy may hold events back to compress them.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/branches/{branch}/questions", status_code=202)
def ask(branch: UUID, body: Ask, listener: Listener) -> dict[str, Any]:
    try:
        words = _storable(body.text)
    except ValueError:
        raise HTTPException(422, {"code": "bad_request", "fields": ["body.text"]}) from None
    try:
        with engine().begin() as connection:
            question, new = questions.ask(
                connection,
                branch,
                listener,
                body.branch_version,
                body.request_id,
                body.input,
                words,
                body.anchor.position(),
                body.parent_question_id,
            )
            if new:
                answers.queue_answer(connection, question, f"answer:{question}")
            state = questions.own_question(connection, question, listener).state
    except REFUSALS as error:
        refuse(error)
    return {"question_id": question, "state": state}


@router.get("/questions/{question}")
def get_question(question: UUID, listener: Listener) -> dict[str, Any]:
    try:
        with engine().begin() as connection:
            row = questions.own_question(connection, question, listener)
            questions.give_up_stuck(connection, row.branch_id)
            row = questions.own_question(connection, question, listener)
            branch = branches.own_branch(connection, row.branch_id, listener)
            return _question(connection, row, branch.voices, listener)
    except REFUSALS as error:
        refuse(error)


@router.post("/questions/{question}/cancel")
def cancel(question: UUID, listener: Listener) -> dict[str, str]:
    try:
        with engine().begin() as connection:
            return {"state": questions.cancel(connection, question, listener)}
    except REFUSALS as error:
        refuse(error)


@router.post("/questions/{question}/retry", status_code=202)
def retry(question: UUID, listener: Listener) -> dict[str, str]:
    try:
        with engine().begin() as connection:
            questions.retry(connection, question, listener)
            answers.queue_answer(connection, question, f"answer:{question}:{uuid4()}")
    except REFUSALS as error:
        refuse(error)
    return {"state": "preparing"}


@router.delete("/questions/{question}")
def remove(
    question: UUID, branch_version: int, listener: Listener, include_followups: bool = False
) -> dict[str, int]:
    try:
        with engine().begin() as connection:
            version = questions.remove(
                connection, question, listener, branch_version, include_followups
            )
    except REFUSALS as error:
        refuse(error)
    return {"version": version}


@router.get("/voices")
def voices(listener: Listener) -> dict[str, Any]:
    with engine().connect() as connection:
        ready = offered(connection)
    return {
        "voices": [
            {
                "id": voice,
                "label": settings().labels[voice],
                "preview": store().address(ref, listener),
            }
            for voice, ref in ready.items()
        ]
    }


@router.put("/branches/{branch}/voices")
def change_voices(branch: UUID, body: Voices, listener: Listener) -> dict[str, int]:
    try:
        with engine().begin() as connection:
            # A voice that this copy already uses can always stay.
            used = branches.own_branch(connection, branch, listener).voices
            if not set(body.voices.values()) <= {*offered(connection), *used.values()}:
                raise HTTPException(422, {"code": "voice_not_offered"})
            version = branches.change_voices(
                connection, branch, listener, body.branch_version, body.voices
            )
            queue_voices(connection, branch, version)
    except ValueError:
        raise HTTPException(422, {"code": "bad_voices"}) from None
    except REFUSALS as error:
        refuse(error)
    return {"version": version}


@router.put("/branches/{branch}/progress", status_code=204)
def save_progress(branch: UUID, body: Progress, listener: Listener) -> None:
    try:
        with engine().begin() as connection:
            # Locked, so the place cannot be in an answer that is being removed.
            branches.own_branch(connection, branch, listener, lock=True)
            content = branches.read_playlist(connection, branch)
            if find(content, body.position.position()) is None:
                raise operations.AnchorNotFoundError
            connection.execute(
                text("""
                    insert into listening_progress (branch_id, device_id, segment_version_id,
                      sentence_id, word, percent)
                    values (:branch, :device, :segment, :sentence, :word, :percent)
                    on conflict (branch_id, device_id) do update set
                      segment_version_id = excluded.segment_version_id,
                      sentence_id = excluded.sentence_id, word = excluded.word,
                      percent = excluded.percent,
                      -- A refresh saves the same place again. That must not hide a later save
                      -- from another device (ES-01 section 7). The percent does not count: an
                      -- answer added on that device changes it.
                      saved_at = case
                        when listening_progress.segment_version_id
                               is distinct from excluded.segment_version_id
                          or listening_progress.sentence_id
                               is distinct from excluded.sentence_id
                          or listening_progress.word is distinct from excluded.word
                        then now()
                        else listening_progress.saved_at
                      end
                """),
                {
                    "branch": branch,
                    "device": body.device_id,
                    "segment": body.position.segment_version_id,
                    "sentence": body.position.sentence_id,
                    "word": body.position.word,
                    "percent": body.percent,
                },
            )
            connection.execute(
                text("""
                    delete from listening_progress where branch_id = :branch and device_id not in (
                      select device_id from listening_progress where branch_id = :branch
                      order by saved_at desc limit :most)
                """),
                {"branch": branch, "most": MOST_DEVICES},
            )
    except REFUSALS as error:
        refuse(error)


@router.get("/branches/{branch}/progress")
def get_progress(branch: UUID, device_id: UUID, listener: Listener) -> dict[str, Any]:
    """Where this device was. A new device starts at the latest place from any device."""
    try:
        with engine().connect() as connection:
            branches.own_branch(connection, branch, listener)
            rows = connection.execute(
                text("""
                    select *, saved_at > now() - interval '1 hour' as recent
                    from listening_progress where branch_id = :branch order by saved_at desc
                """),
                {"branch": branch},
            ).all()
    except REFUSALS as error:
        refuse(error)
    mine = next((row for row in rows if row.device_id == device_id), None)
    latest = rows[0] if rows else None
    other = latest if mine and latest and latest is not mine and latest.recent else None
    return {"position": _place(mine or latest), "other_device": _place(other)}


def _place(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "segment_version_id": row.segment_version_id,
        "sentence_id": row.sentence_id,
        "word": row.word,
    }


class Questions(Strict):
    on: bool


@router.put("/episodes/{episode}/questions", status_code=204)
def switch_questions(episode: UUID, body: Questions, owner: Listener) -> None:
    """Works at once, also for a published episode (ASK-015)."""
    query = "update episode set live_questions = :on where id = :id and owner_id = :owner"
    with engine().begin() as connection:
        values = {"on": body.on, "id": episode, "owner": owner}
        if not connection.execute(text(query), values).rowcount:
            raise HTTPException(404, {"code": "not_found"})


@router.post("/branches/{branch}/clips", status_code=202)
async def add_clip(branch: UUID, request: Request, listener: Listener) -> dict[str, UUID]:
    """The body is the recording, as the browser made it."""
    clip = bytearray()
    async for part in request.stream():
        clip += part
        if len(clip) > LONGEST_BYTES:
            raise HTTPException(413, {"code": "too_large"})
    if not clip:
        raise HTTPException(422, {"code": "bad_request", "fields": ["body"]})

    def save() -> UUID:
        with engine().begin() as connection:
            return clips.add(connection, branch, listener, bytes(clip))

    try:
        return {"clip_id": await run_in_threadpool(save)}
    except REFUSALS as error:
        refuse(error)


@router.get("/clips/{clip}")
def get_clip(clip: UUID, listener: Listener) -> dict[str, Any]:
    try:
        with engine().connect() as connection:
            row = clips.read(connection, clip, listener)
    except REFUSALS as error:
        refuse(error)
    return {"state": row.state, "text": row.text}


@router.delete("/clips/{clip}", status_code=204)
def forget_clip(clip: UUID, listener: Listener) -> None:
    try:
        with engine().begin() as connection:
            clips.read(connection, clip, listener)
            clips.forget(connection, clip)
    except REFUSALS as error:
        refuse(error)
