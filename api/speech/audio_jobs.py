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
from api.speech.contract import SAMPLE_RATE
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
    key = f"voices:{branch}:{version}"
    add_job(connection, "background", "voice_audio", payload, key=key)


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
        row = render(engine(), store(), line, master.voices[line.speaker_id])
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
        render(engine(), store(), line, voices[line.speaker_id])

    def commit(connection: Connection) -> None:
        _lock(connection, version)
        publish_if_ready(connection, version)

    return commit


def voice_audio(payload: dict[str, Any]) -> Commit:
    branch = UUID(payload["branch_id"])
    with engine().connect() as connection:
        query = "select episode_version_id, voices from branch where id = :id"
        row = connection.execute(text(query), {"id": branch}).one()
        voices = row.voices
        lines = list(dict.fromkeys(i.segment for i in read_items(connection, branch)))
        chapters = (
            connection.execute(
                text("select number from chapter where episode_version_id = :id order by number"),
                {"id": row.episode_version_id},
            )
            .scalars()
            .all()
        )
        master = _master(connection, row.episode_version_id)
        script = {
            chapter: [i.segment for i in read_items(connection, master.id) if i.chapter == chapter]
            for chapter in chapters
        }
    for line in lines:
        render(engine(), store(), line, voices[line.speaker_id])
    joined = [
        _joined_chapter(row.episode_version_id, chapter, voices, script[chapter])
        for chapter in chapters
    ]

    def commit(connection: Connection) -> None:
        _lock(connection, row.episode_version_id)
        for chapter in joined:
            connection.execute(
                text("""
                    insert into chapter_audio (episode_version_id, chapter, voices, provider,
                      file_ref, duration_ms, starts)
                    values (:version, :chapter, :voices, :provider, :file, :duration, :starts)
                    on conflict do nothing
                """),
                chapter,
            )

    return commit


def _joined_chapter(
    version: UUID, chapter: int, voices: dict[str, str], lines: list[Segment]
) -> dict[str, Any]:
    """One chapter file in this set of voices, from the script lines already rendered."""
    parts: list[tuple[Segment, bytes]] = []
    for line in lines:
        stored = render(engine(), store(), line, voices[line.speaker_id])
        times = json.loads(store().read(stored["timings_ref"]))
        parts.append((line, audio.from_wav(store().read(times["master_ref"]))))
    sound, starts = join(parts)
    return {
        "version": version,
        "chapter": chapter,
        "voices": json.dumps(voices),
        "provider": settings().provider,
        "file": store().put(audio.for_player(sound), "m4a"),
        "duration": len(sound) // 2 * 1000 // SAMPLE_RATE,
        "starts": json.dumps(starts),
    }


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
