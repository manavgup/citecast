"""Audio made in the background: whole chapters, prepared answers, and a change of voice.

The queue tries a job again when the engine is down. After the last try, use_fallback queues the
whole job again for the fallback engine, so one chapter never has the voices of two engines.
"""

import json
import logging
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from api.database import engine
from api.playback.model import Segment
from api.playback.playlist import read_items, read_segments
from api.speech import audio
from api.speech.contract import (
    SAMPLE_RATE,
    BadOutputError,
    RejectedError,
    SpeechError,
    UnavailableError,
)
from api.speech.renders import LINE_MS, render, respelled, without_audio
from api.speech.settings import settings
from api.storage import store
from workers.queue import Commit, Job, add_job, key_after_failures

# A new speaker answers after a short breath. Each line already ends with 150 ms of silence.
BREATH_MS = 120

log = logging.getLogger(__name__)


def queue_episode(connection: Connection, version: UUID) -> None:
    """The last of these jobs to finish publishes the episode. Safe to call again."""
    engine_name = settings().provider
    for number in _without_file(connection, version):
        payload = {"episode_version_id": str(version), "chapter": number}
        key = key_after_failures(connection, f"chapter:{engine_name}:{version}:{number}")
        add_job(connection, "background", "chapter_audio", payload, key=key)
    payload = {"episode_version_id": str(version)}
    key = key_after_failures(connection, f"answers:{engine_name}:{version}")
    add_job(connection, "background", "answer_audio", payload, key=key)


def queue_voices(connection: Connection, branch: UUID, version: int) -> None:
    payload = {"branch_id": str(branch)}
    key = f"voices:{branch}:{version}"
    add_job(connection, "background", "voice_audio", payload, key=key)
    # What the listener hears next does not wait behind whole episodes (ES-03 section 9).
    _queue_ahead(connection, payload | {"version": version, "line": 0})


def use_fallback(connection: Connection, job: Job, error: Exception) -> None:
    """After a job's last try. Only an engine that fails is replaced, not a line it refused."""
    if job.kind not in ("chapter_audio", "answer_audio", "voice_audio", "check_line"):
        return
    failed = isinstance(error, UnavailableError | BadOutputError)
    if not failed or job.payload.get("fallback") or settings().fallback is None:
        log.error("%s job %s needs a person.", job.kind, job.id)
        return
    log.warning("%s job %s moves to the fallback engine.", job.kind, job.id)
    payload = job.payload | {"fallback": True}
    add_job(connection, "background", job.kind, payload, key=f"fallback:{job.id}")


def engines() -> list[str]:
    """Whose chapters can be played."""
    chosen = settings()
    return [chosen.provider, *([chosen.fallback] if chosen.fallback else [])]


def _without_file(connection: Connection, version: UUID) -> list[int]:
    """Chapters with no file yet, from either the engine in use or its fallback."""
    query = """
        select c.number from chapter c where c.episode_version_id = :id and not exists (
          select 1 from chapter_audio a where a.episode_version_id = c.episode_version_id
            and a.chapter = c.number and a.voices = cast(:voices as jsonb)
            and a.provider = any(:engines))
        order by c.number
    """
    voices = json.dumps(_master(connection, version).voices)
    values = {"id": version, "voices": voices, "engines": engines()}
    return list(connection.execute(text(query), values).scalars())


def _master(connection: Connection, version: UUID) -> Any:
    query = "select id, voices from branch where episode_version_id = :id and listener_id is null"
    return connection.execute(text(query), {"id": version}).one()


def _prepared(connection: Connection, version: UUID) -> list[Segment]:
    query = "select sample from episode_version where id = :id"
    sample = connection.execute(text(query), {"id": version}).scalar_one()
    lines = [UUID(key) for answer in sample.get("answers", []) for key in answer["lines"]]
    return read_segments(connection, lines)


def join(parts: Sequence[tuple[Segment, bytes]]) -> tuple[bytes, dict[str, int]]:
    """One sound for a chapter, and where each line starts in it."""
    sound = bytearray()
    starts: dict[str, int] = {}
    breath = bytes(BREATH_MS * SAMPLE_RATE // 1000 * 2)
    speaker = None
    for segment, samples in parts:
        if speaker not in (None, segment.speaker_id):
            sound += breath
        speaker = segment.speaker_id
        starts[str(segment.id)] = len(sound) // 2 * 1000 // SAMPLE_RATE
        sound += samples
    return bytes(sound), starts


def speak_chapter(version: UUID, chapter: int, fallback: bool = False) -> dict[str, Any]:
    """Voices each line, reusing what is there, and joins them. Returns the row to save.

    It goes on after a word that the voice does not know, and names all of them in one error.
    """
    with engine().connect() as connection:
        master = _master(connection, version)
        lines = [i.segment for i in read_items(connection, master.id) if i.chapter == chapter]
        say = respelled(connection, version)
    parts: list[tuple[Segment, bytes]] = []
    unknown: list[str] = []
    for line in lines:
        try:
            voice = master.voices[line.speaker_id]
            row = render(engine(), store(), line, voice, say, fallback=fallback)
        except RejectedError as error:
            if not error.words:
                raise
            unknown += error.words
            continue
        times = json.loads(store().read(row["timings_ref"]))
        parts.append((line, audio.from_wav(store().read(times["master_ref"]))))
    if unknown:
        raise RejectedError("Some words have no pronunciation.", tuple(dict.fromkeys(unknown)))
    sound, starts = join(parts)
    return {
        "version": version,
        "chapter": chapter,
        "voices": json.dumps(master.voices),
        "provider": settings(fallback).provider,
        "file": store().put(audio.for_player(sound), "m4a"),
        "duration": len(sound) // 2 * 1000 // SAMPLE_RATE,
        "starts": json.dumps(starts),
        "lines": "",
    }


def save_chapter(connection: Connection, row: dict[str, Any]) -> None:
    connection.execute(
        text("""
            insert into chapter_audio (episode_version_id, chapter, voices, provider, lines,
              file_ref, duration_ms, starts)
            values (:version, :chapter, :voices, :provider, :lines, :file, :duration, :starts)
            on conflict do nothing
        """),
        row,
    )


def chapter_audio(payload: dict[str, Any]) -> Commit:
    """For a hand-written episode. api/writing/speak.py does the same for one made here."""
    version = UUID(payload["episode_version_id"])
    row = speak_chapter(version, payload["chapter"], payload.get("fallback", False))

    def commit(connection: Connection) -> None:
        _lock(connection, version)
        save_chapter(connection, row)
        publish_if_ready(connection, version)

    return commit


def answer_audio(payload: dict[str, Any]) -> Commit:
    """Prepared answers are spoken ahead of time, so the demonstration does not wait for them."""
    version = UUID(payload["episode_version_id"])
    with engine().connect() as connection:
        voices = _master(connection, version).voices
        lines = _prepared(connection, version)
    for line in lines:
        voice = voices[line.speaker_id]
        render(engine(), store(), line, voice, fallback=payload.get("fallback", False))

    def commit(connection: Connection) -> None:
        _lock(connection, version)
        publish_if_ready(connection, version)

    return commit


LINES_AHEAD = 8  # about 30 seconds


def voice_ahead(payload: dict[str, Any]) -> Commit:
    """One of the next lines after the listener's place, in the new voices.

    One line for each job, because questions use the same worker and must not wait for more.
    """
    branch = UUID(payload["branch_id"])
    number: int = payload["line"]
    with engine().connect() as connection:
        query = "select voices, episode_version_id from branch where id = :id"
        voices, version = connection.execute(text(query), {"id": branch}).one()
        say = respelled(connection, version)
        lines: list[Segment] = list(
            dict.fromkeys(i.segment for i in read_items(connection, branch))
        )
        query = """
            select segment_version_id from listening_progress
            where branch_id = :id order by saved_at desc limit 1
        """
        place = connection.execute(text(query), {"id": branch}).scalar_one_or_none()
    first = next((n for n, line in enumerate(lines) if line.id == place), 0)
    ahead = lines[first : first + LINES_AHEAD]
    if number >= len(ahead):
        return lambda _: None
    try:
        line = ahead[number]
        render(engine(), store(), line, voices[line.speaker_id], say, deadline_ms=LINE_MS)
    except SpeechError as error:
        # The job for the whole copy tries again, and can use the fallback.
        log.warning("A line ahead has no new voice yet: %s", type(error).__name__)
        return lambda _: None
    after = payload | {"line": number + 1}
    return lambda c: _queue_ahead(c, after)


def _queue_ahead(connection: Connection, payload: dict[str, Any]) -> None:
    key = f"ahead:{payload['branch_id']}:{payload['version']}:{payload['line']}"
    add_job(connection, "live", "voice_ahead", payload, key=key)


def voice_audio(payload: dict[str, Any]) -> Commit:
    branch = UUID(payload["branch_id"])
    with engine().connect() as connection:
        query = "select voices, episode_version_id from branch where id = :id"
        voices, version = connection.execute(text(query), {"id": branch}).one()
        say = respelled(connection, version)
        lines = list(dict.fromkeys(i.segment for i in read_items(connection, branch)))
    failed: SpeechError | None = None
    fallback = payload.get("fallback", False)
    for line in lines:
        # One line that cannot be said must not keep the others in the old voice.
        try:
            voice = voices[line.speaker_id]
            render(engine(), store(), line, voice, say, fallback=fallback)
        except UnavailableError:
            raise
        except SpeechError as error:
            failed = error
    if failed:
        raise failed
    return lambda _: None


def _lock(connection: Connection, version: UUID) -> None:
    """Two jobs that finish together would otherwise each think the other is still working."""
    query = "select 1 from episode_version where id = :id for update"
    connection.execute(text(query), {"id": version})


def publish_if_ready(connection: Connection, version: UUID) -> bool:
    """Publishes a hand-written episode once every chapter and prepared answer has its audio.

    People publish every other episode (ES-07).
    """
    made = "select 1 from making where episode_version_id = :id"
    if connection.execute(text(made), {"id": version}).first():
        return False
    prepared = [line.id for line in _prepared(connection, version)]
    if _without_file(connection, version) or without_audio(connection, prepared):
        return False
    connection.execute(
        text(
            "update episode_version set published_at = now()"
            " where id = :id and published_at is null"
        ),
        {"id": version},
    )
    return True


# What a person is told about a job that failed. The queue keeps only the kind of error.
WHY = {
    "UnavailableError": "engine_unavailable",
    "BadOutputError": "bad_audio",
    "RejectedError": "line_refused",
    "NotAllowedError": "engine_not_allowed",
}


def progress(connection: Connection, version: UUID) -> dict[str, Any] | None:
    """What is ready, and what needs a person because its last try failed (ES-03 section 9)."""
    published = connection.execute(
        text("select published_at is not null from episode_version where id = :id"), {"id": version}
    ).scalar_one_or_none()
    if published is None:
        return None
    newest = connection.execute(
        text("""
            select distinct on (kind, payload ->> 'chapter')
              payload ->> 'chapter' as chapter, state, error from job
            where kind in ('chapter_audio', 'answer_audio')
              and payload ->> 'episode_version_id' = :id
            order by kind, payload ->> 'chapter', created_at desc
        """),
        {"id": str(version)},
    ).all()
    jobs = {row.chapter: row for row in newest}  # The prepared answers have no chapter.

    def state(chapter: str | None, waiting: bool) -> dict[str, Any]:
        job = jobs.get(chapter)
        if not waiting:
            return {"state": "ready", "reason": None}
        if job is None or job.state != "failed":
            return {"state": "making", "reason": None}
        return {"state": "needs_you", "reason": WHY.get(job.error, "worker_failed")}

    waiting = _without_file(connection, version)
    query = "select number from chapter where episode_version_id = :id order by number"
    numbers = connection.execute(text(query), {"id": version}).scalars()
    prepared = [line.id for line in _prepared(connection, version)]
    return {
        "published": published,
        "chapters": [{"number": n} | state(str(n), n in waiting) for n in numbers],
        "answers": state(None, bool(without_audio(connection, prepared))),
    }
