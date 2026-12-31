"""The voices a listener can choose, with a preview of each (ES-03 section 7).

Opening and bridge lines are the same every time, so they are made ahead in every voice. A voice
is offered only when its preview and all of those lines are ready (SPK-012). A voice with no
licence, or one that sounds like another, stops the settings from loading at all (SPK-013).
"""

import hashlib
from contextlib import suppress
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import Connection, text

from api.database import engine
from api.playback.answers import save_segments
from api.playback.model import Segment, Sentence
from api.playback.playlist import read_segments
from api.speech.contract import RejectedError
from api.speech.renders import render
from api.speech.settings import settings
from api.storage import store
from workers.queue import Commit, add_job, key_after_failures

# The same words in every voice, so that a listener can compare them.
PREVIEW = "Hello. I am one of the AI voices for this podcast, and this is how I sound."


def _preview(voice: str) -> Segment:
    """Its ID holds the engine's voice, so a name that gets another voice needs a new preview."""
    name = f"citecast:preview:{settings().provider}:{settings().voice(voice)}:{PREVIEW}"
    return Segment(
        uuid5(NAMESPACE_URL, name), "preview", "script", (Sentence("s1", tuple(PREVIEW.split())),)
    )


def _word(word: str, say: str, voice: str) -> tuple[Segment, str]:
    """The line for one word, and the key of its job."""
    name = f"citecast:word:{settings().provider}:{settings().voice(voice)}:{word}:{say}"
    key = uuid5(NAMESPACE_URL, name)
    return Segment(key, "preview", "script", (Sentence("s1", (word,)),)), f"word:{key}"


def hear_word(connection: Connection, word: str, say: str, voice: str) -> tuple[str, str | None]:
    """`making`, `ready` with its file, or `refused`. The live worker makes it, as someone waits."""
    segment, key = _word(word, say, voice)
    query = """
        select file_ref from audio_render
        where segment_version_id = :id and state = 'finished' limit 1
    """
    if file := connection.execute(text(query), {"id": segment.id}).scalar_one_or_none():
        return "ready", file
    payload = {"word": word, "say": say, "voice": voice}
    if add_job(connection, "live", "say_word", payload, key=key):
        return "making", None
    query = "select state from job where key = :key"
    state = connection.execute(text(query), {"key": key}).scalar_one_or_none()
    return "refused" if state in ("done", "failed") else "making", None


def say_word(payload: dict[str, Any]) -> Commit:
    segment, _ = _word(payload["word"], payload["say"], payload["voice"])
    with engine().begin() as connection:
        save_segments(connection, [segment])
    # The voice may not know the new spelling either. No sound then means "refused".
    with suppress(RejectedError):
        render(engine(), store(), segment, payload["voice"], {payload["word"]: payload["say"]})
    return lambda _: None


def _fixed_lines(connection: Connection, *, published: bool) -> list[UUID]:
    """The first opening line and the bridge of every prepared answer."""
    rows = connection.execute(
        text("""
            select distinct s.id from episode_version v
            cross join jsonb_array_elements(v.sample -> 'answers') answer
            cross join jsonb_array_elements_text(answer -> 'lines') with ordinality line(id, place)
            join segment_version s on s.id = cast(line.id as uuid)
            where (s.origin = 'bridge' or (s.origin = 'acknowledgement' and line.place = 1))
              and (v.published_at is not null or not :published)
            order by s.id
        """),
        {"published": published},
    )
    return list(rows.scalars())


def queue_catalogue(connection: Connection) -> None:
    """One job for each voice, so a voice that fails does not hold up the others."""
    lines = [str(line) for line in _fixed_lines(connection, published=False)]
    for voice in settings().voices:
        content = hashlib.sha256(" ".join([str(_preview(voice).id), *lines]).encode()).hexdigest()
        key = key_after_failures(connection, f"catalogue:{voice}:{content}")
        add_job(connection, "background", "catalogue_audio", {"voice": voice}, key=key)


def catalogue_audio(payload: dict[str, Any]) -> Commit:
    voice = payload["voice"]
    preview = _preview(voice)
    with engine().begin() as connection:
        save_segments(connection, [preview])
        lines = read_segments(connection, _fixed_lines(connection, published=False))
    # The preview is last, so it is never there before the lines.
    for line in [*lines, preview]:
        render(engine(), store(), line, voice)
    return lambda _: None


def offered(connection: Connection) -> dict[str, str]:
    """The voices that can be chosen now, each with the file of its preview."""
    lines = set(_fixed_lines(connection, published=True))
    previews = {voice: _preview(voice).id for voice in settings().voices}
    rows = connection.execute(
        text("""
            select voice, segment_version_id, file_ref from audio_render
            where segment_version_id = any(:ids) and provider = :provider and state = 'finished'
        """),
        {"ids": [*lines, *previews.values()], "provider": settings().provider},
    )
    ready: dict[str, dict[UUID, str]] = {voice: {} for voice in previews}
    for row in rows:
        ready.get(row.voice, {})[row.segment_version_id] = row.file_ref
    return {
        voice: ready[voice][preview]
        for voice, preview in previews.items()
        if lines | {preview} <= ready[voice].keys()
    }
