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
from api.speech.contract import SAMPLE_RATE, RejectedError, SpeechError
from api.speech.renders import render, respelled, without_audio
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


def speak_chapter(version: UUID, chapter: int) -> dict[str, Any]:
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
            row = render(engine(), store(), line, master.voices[line.speaker_id], say)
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
        "provider": settings().provider,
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
    row = speak_chapter(version, payload["chapter"])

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
        render(engine(), store(), line, voices[line.speaker_id])

    def commit(connection: Connection) -> None:
        _lock(connection, version)
        publish_if_ready(connection, version)

    return commit


def voice_audio(payload: dict[str, Any]) -> Commit:
    branch = UUID(payload["branch_id"])
    with engine().connect() as connection:
        query = "select voices, episode_version_id from branch where id = :id"
        voices, version = connection.execute(text(query), {"id": branch}).one()
        say = respelled(connection, version)
        lines = list(dict.fromkeys(i.segment for i in read_items(connection, branch)))
    failed: SpeechError | None = None
    for line in lines:
        # One line that cannot be said must not keep the others in the old voice.
        try:
            render(engine(), store(), line, voices[line.speaker_id], say)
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
