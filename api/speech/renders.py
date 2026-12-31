"""Makes the audio for a line once, and finds it again (ES-03 sections 4 and 8)."""

import hashlib
import json
from collections.abc import Iterable
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text

from api.playback.model import Segment
from api.speech import audio
from api.speech import say as rules
from api.speech.check import verify
from api.speech.contract import RejectedError, SpeechRequest, check
from api.speech.settings import provider, settings
from api.storage import FileStore


def _spoken(segment: Segment) -> rules.Spoken:
    words = tuple(word for sentence in segment.sentences for word in sentence.words)
    try:
        return rules.say(words, settings().pronunciations)
    except rules.CannotSayError as error:
        raise RejectedError(str(error)) from None


def _key(segment: Segment, voice: str, spoken: str) -> str:
    can = provider().capabilities()
    parts = [
        # The script is part of the key, because the times are for its words.
        [[sentence.id, *sentence.words] for sentence in segment.sentences],
        spoken,
        [can.provider, can.model_version, settings().voice(voice), rules.VERSION, audio.VERSION],
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _times(segment: Segment, spoken: rules.Spoken, done: audio.Finished) -> list[dict[str, Any]]:
    """A start for each sentence, and a start and end for each script word."""
    result: list[dict[str, Any]] = []
    counts, place = iter(spoken.counts), 0
    for number, sentence in enumerate(segment.sentences):
        words: list[tuple[int, int]] = []
        first = place
        for _ in sentence.words:
            size = next(counts)
            words.append((done.words[place].start_ms, done.words[place + size - 1].end_ms))
            place += size
        start = 0
        if number:
            before = done.words[first - 1].start_ms + 120
            at = words[0][0]
            start = audio.quietest(done.samples, max(before, at - 450), at + 60)
            start = max(start, result[-1]["start_ms"] + 1)
        result.append({"id": sentence.id, "start_ms": start, "words": words})
    return result


def _save(connection: Connection, segment: Segment, row: dict[str, Any]) -> None:
    connection.execute(
        text("""
            insert into audio_render (id, segment_version_id, voice, provider, model_version,
              cache_key, script_text, spoken_text, file_ref, timings_ref, duration_ms, checksum,
              state)
            values (:id, :segment, :voice, :provider, :model_version, :cache_key, :script_text,
              :spoken_text, :file_ref, :timings_ref, :duration_ms, :checksum, 'finished')
            on conflict (segment_version_id, cache_key) do nothing
        """),
        row | {"id": uuid4(), "segment": segment.id},
    )


def render(engine: Engine, store: FileStore, segment: Segment, voice: str) -> dict[str, Any]:
    """Makes sure this line has finished audio in this voice, and says what was stored."""
    spoken = _spoken(segment)
    key = _key(segment, voice, spoken.text)
    columns = "voice, provider, model_version, cache_key, script_text, spoken_text, file_ref,"
    query = text(f"""
        select {columns} timings_ref, duration_ms, checksum from audio_render
        where cache_key = :key and state = 'finished' limit 1
    """)  # noqa: S608 - the column names are fixed above
    with engine.connect() as connection:
        found = connection.execute(query, {"key": key}).mappings().one_or_none()
    if found:
        # The same words in the same voice. Only the voice's name could differ.
        row = dict(found) | {"voice": voice}
    else:
        request = SpeechRequest(spoken.text, settings().voice(voice))
        made = provider().synthesize(request)
        check(request, made)
        done = audio.finish(made.samples, made.words)
        script = " ".join(w for s in segment.sentences for w in s.words)
        verify(script, spoken.text, done.samples, key)
        file = store.put(audio.for_player(done.samples), "m4a")
        times = {
            "duration_ms": done.duration_ms,
            "master_ref": store.put(audio.wav(done.samples), "wav"),
            "sentences": _times(segment, spoken, done),
        }
        timings = store.put(json.dumps(times).encode(), "json")
        # Read back, so a finished render always has a whole file.
        checksum = hashlib.sha256(store.read(file)).hexdigest()
        if not file.startswith(checksum):
            raise OSError("The stored audio is not what was written.")
        can = provider().capabilities()
        row = {
            "voice": voice,
            "provider": can.provider,
            "model_version": can.model_version,
            "cache_key": key,
            "script_text": script,
            "spoken_text": spoken.text,
            "file_ref": file,
            "timings_ref": timings,
            "duration_ms": done.duration_ms,
            "checksum": checksum,
        }
    with engine.begin() as connection:
        _save(connection, segment, row)
    return row


def without_audio(connection: Connection, segments: Iterable[UUID]) -> set[UUID]:
    """Those with no finished audio in any voice."""
    wanted = set(segments)
    query = """
        select distinct segment_version_id from audio_render
        where segment_version_id = any(:ids) and state = 'finished'
    """
    found = connection.execute(text(query), {"ids": list(wanted)}).scalars()
    return wanted - set(found)
