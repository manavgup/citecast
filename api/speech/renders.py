"""Makes the audio for a line once, and finds it again (ES-03 sections 4 and 8)."""

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text

from api.playback.model import Segment
from api.speech import audio, word_times
from api.speech import say as rules
from api.speech.contract import (
    BadOutputError,
    RejectedError,
    SpeechError,
    SpeechRequest,
    check,
)
from api.speech.settings import provider, settings
from api.storage import FileStore

log = logging.getLogger(__name__)


LINE_MS = 5_000  # for each of two tries (ES-03 section 9)


def respelled(connection: Connection, version: UUID) -> dict[str, str]:
    """How the owner of the documents says words that no engine knows (ES-06 section 7)."""
    query = """
        select p.word, p.say from pronunciation p
        join episode e on e.collection_id = p.collection_id
        join episode_version v on v.episode_id = e.id where v.id = :id
    """
    return {row.word: row.say for row in connection.execute(text(query), {"id": version})}


def _spoken(segment: Segment, say: Mapping[str, str]) -> rules.Spoken:
    words = tuple(word for sentence in segment.sentences for word in sentence.words)
    try:
        return rules.say(words, settings().pronunciations | dict(say))
    except rules.CannotSayError as error:
        raise RejectedError(str(error)) from None


def _script_words(segment: Segment, spoken: rules.Spoken, refused: tuple[str, ...]) -> list[str]:
    """The words on screen that hold what the engine refused, because a person respells those."""
    said, place = spoken.text.split(), 0
    found: list[str] = []
    words = (word for sentence in segment.sentences for word in sentence.words)
    for word, count in zip(words, spoken.counts, strict=True):
        part = " ".join(said[place : place + count])
        place += count
        core = rules.core(word)
        pieces = {piece.strip(".,;:!?…") for piece in [part, *re.split(r"[\s-]+", part)]}
        if core not in found and pieces & set(refused):
            found.append(core)
    return found or list(refused)


def _key(segment: Segment, voice: str, spoken: str, fallback: bool) -> str:
    can = provider(fallback).capabilities()
    parts = [
        # The script is part of the key, because the times are for its words.
        [[sentence.id, *sentence.words] for sentence in segment.sentences],
        spoken,
        [
            *[can.provider, can.model_version, settings(fallback).voice(voice)],
            *[rules.VERSION, audio.VERSION],
        ],
    ]
    if not can.word_timings:
        parts.append(word_times.VERSION)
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


def _speak(request: SpeechRequest, fallback: bool) -> tuple[audio.Finished, bytes]:
    """The finished sound, and the file for the player. Bad output is asked for once more."""
    for last_try in (False, True):
        try:
            made = word_times.with_times(request, provider(fallback).synthesize(request))
            words = check(request, made)
            done = audio.finish(made.samples, words)
            return done, audio.for_player(done.samples)
        except BadOutputError:
            if last_try:
                raise
    raise AssertionError


def render(
    engine: Engine,
    store: FileStore,
    segment: Segment,
    voice: str,
    say: Mapping[str, str] | None = None,
    *,
    fallback: bool = False,
    deadline_ms: int = 60_000,
) -> dict[str, Any]:
    """Makes sure this line has finished audio in this voice, and says what was stored."""
    try:
        return _render(engine, store, segment, voice, say or {}, fallback, deadline_ms)
    except SpeechError as error:
        # A person needs to know which line it was. Why a line was refused could repeat its words.
        why = "" if isinstance(error, RejectedError) else error
        log.warning("Line %s was not spoken: %s %s", segment.id, type(error).__name__, why)
        raise


def _render(
    engine: Engine,
    store: FileStore,
    segment: Segment,
    voice: str,
    say: Mapping[str, str],
    fallback: bool,
    deadline_ms: int,
) -> dict[str, Any]:
    spoken = _spoken(segment, say)
    key = _key(segment, voice, spoken.text, fallback)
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
        request = SpeechRequest(spoken.text, settings(fallback).voice(voice), deadline_ms)
        try:
            done, encoded = _speak(request, fallback)
        except RejectedError as error:
            words = _script_words(segment, spoken, error.words)
            raise RejectedError(str(error), tuple(words)) from None
        file = store.put(encoded, "m4a")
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
        can = provider(fallback).capabilities()
        row = {
            "voice": voice,
            "provider": can.provider,
            "model_version": can.model_version,
            "cache_key": key,
            "script_text": " ".join(w for s in segment.sentences for w in s.words),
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
