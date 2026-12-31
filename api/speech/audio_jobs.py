"""Audio made in the background: whole chapters, prepared answers, and a change of voice."""

import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from api.database import engine
from api.playback.model import Segment
from api.playback.playlist import read_items, read_segments
from api.speech import audio
from api.speech.contract import SAMPLE_RATE, SpeechError
from api.speech.renders import render, without_audio
from api.speech.settings import settings
from api.storage import store
from workers.queue import Commit, add_job, key_after_failures

# A new speaker answers after a short breath. Each line already ends with 150 ms of silence.
BREATH_MS = 120


def queue_episode(connection: Connection, version: UUID) -> None:
    """The last of these jobs to finish publishes the episode. Safe to call again."""
    engine_name = settings().provider
    query = "select number from chapter where episode_version_id = :id order by number"
    for number in connection.execute(text(query), {"id": version}).scalars().all():
        payload = {"episode_version_id": str(version), "chapter": number}
        key = key_after_failures(connection, f"chapter:{engine_name}:{version}:{number}")
        add_job(connection, "background", "chapter_audio", payload, key=key)
    payload = {"episode_version_id": str(version)}
    key = key_after_failures(connection, f"answers:{engine_name}:{version}")
    add_job(connection, "background", "answer_audio", payload, key=key)


def queue_voices(connection: Connection, branch: UUID, version: int) -> None:
    payload = {"branch_id": str(branch)}
    # Lines just ahead of the listener are live; the rest of the copy is bulk (ES-03 section 9).
    add_job(connection, "live", "voice_ahead", payload, key=f"voices-ahead:{branch}:{version}")
    add_job(connection, "background", "voice_audio", payload, key=f"voices:{branch}:{version}")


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


def chapter_audio(payload: dict[str, Any]) -> Commit:
    version, chapter = UUID(payload["episode_version_id"]), payload["chapter"]
    with engine().connect() as connection:
        master = _master(connection, version)
        lines = [i.segment for i in read_items(connection, master.id) if i.chapter == chapter]
    parts: list[tuple[Segment, bytes]] = []
    for line in lines:
        row = render(engine(), store(), line, master.voices[line.speaker_id], pool="background")
        times = json.loads(store().read(row["timings_ref"]))
        parts.append((line, audio.from_wav(store().read(times["master_ref"]))))
    sound, starts = join(parts)
    row = {
        "version": version,
        "chapter": chapter,
        "voices": json.dumps(master.voices),
        "provider": settings().provider,
        "file": store().put(audio.for_player(sound), "m4a"),
        "duration": len(sound) // 2 * 1000 // SAMPLE_RATE,
        "starts": json.dumps(starts),
    }

    def commit(connection: Connection) -> None:
        _lock(connection, version)
        connection.execute(
            text("""
                insert into chapter_audio (episode_version_id, chapter, voices, provider,
                  file_ref, duration_ms, starts)
                values (:version, :chapter, :voices, :provider, :file, :duration, :starts)
                on conflict do nothing
            """),
            row,
        )
        publish_if_ready(connection, version)

    return commit


def answer_audio(payload: dict[str, Any]) -> Commit:
    """Prepared answers are spoken ahead of time, so the demonstration does not wait for them."""
    version = UUID(payload["episode_version_id"])
    with engine().connect() as connection:
        voices = _master(connection, version).voices
        lines = _prepared(connection, version)
    for line in lines:
        render(engine(), store(), line, voices[line.speaker_id], pool="background")

    def commit(connection: Connection) -> None:
        _lock(connection, version)
        publish_if_ready(connection, version)

    return commit


# How far ahead a voice change is treated as live. Thirty seconds covers the wait for the next
# lines; eight lines is the cap when those lines have no stored length yet.
AHEAD_MS = 30_000
AHEAD_LINES = 8


def _ahead(connection: Connection, branch: UUID) -> list[Segment]:
    """The lines the listener is about to hear, starting at the latest saved place."""
    items = read_items(connection, branch)
    lines = list(dict.fromkeys(item.segment for item in items))
    place = connection.execute(
        text("""
            select segment_version_id from listening_progress
            where branch_id = :id order by saved_at desc limit 1
        """),
        {"id": branch},
    ).scalar_one_or_none()
    start = 0
    if place:
        start = next((n for n, line in enumerate(lines) if line.id == place), 0)
    chosen: list[Segment] = []
    heard = 0
    for line in lines[start:]:
        chosen.append(line)
        length = connection.execute(
            text("""
                select duration_ms from audio_render
                where segment_version_id = :id and state = 'finished'
                order by created_at desc limit 1
            """),
            {"id": line.id},
        ).scalar_one_or_none()
        heard += length or 0
        if heard >= AHEAD_MS or len(chosen) >= AHEAD_LINES:
            break
    return chosen


def voice_ahead(payload: dict[str, Any]) -> Commit:
    """The live part of a voice change: lines just ahead of the listener."""
    branch = UUID(payload["branch_id"])
    with engine().connect() as connection:
        query = "select voices from branch where id = :id"
        voices = connection.execute(text(query), {"id": branch}).scalar_one()
        lines = _ahead(connection, branch)
    failed: SpeechError | None = None
    for line in lines:
        # One line that cannot be said must not keep the others in the old voice.
        try:
            render(engine(), store(), line, voices[line.speaker_id], pool="live")
        except SpeechError as error:
            failed = error
    if failed:
        raise failed
    return lambda _: None


def voice_audio(payload: dict[str, Any]) -> Commit:
    branch = UUID(payload["branch_id"])
    with engine().connect() as connection:
        query = "select voices from branch where id = :id"
        voices = connection.execute(text(query), {"id": branch}).scalar_one()
        lines = list(dict.fromkeys(i.segment for i in read_items(connection, branch)))
    failed: SpeechError | None = None
    for line in lines:
        # One line that cannot be said must not keep the others in the old voice.
        try:
            render(engine(), store(), line, voices[line.speaker_id], pool="background")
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
    """Publishes once every chapter and every prepared answer has its audio."""
    master = _master(connection, version)
    missing = connection.execute(
        text("""
            select count(*) from chapter c where c.episode_version_id = :id and not exists (
              select 1 from chapter_audio a where a.episode_version_id = c.episode_version_id
                and a.chapter = c.number and a.voices = cast(:voices as jsonb)
                and a.provider = :provider)
        """),
        {
            "id": version,
            "voices": json.dumps(master.voices),
            "provider": settings().provider,
        },
    ).scalar_one()
    if missing or without_audio(connection, [s.id for s in _prepared(connection, version)]):
        return False
    connection.execute(
        text(
            "update episode_version set published_at = now()"
            " where id = :id and published_at is null"
        ),
        {"id": version},
    )
    return True
