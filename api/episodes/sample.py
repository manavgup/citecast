"""Loads the hand-written episodes in samples/ and queues their audio. Safe to run again.

python -m api.episodes.sample

The background worker publishes each one when its audio is ready. A published version never changes,
so an edited sample is added as a new version. Its source passages and prepared answers are kept
with the version until documents (ES-04) and live answers (ES-10) have tables.
"""

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, text

from api.database import engine
from api.playback.answers import plain
from api.playback.order_keys import first_keys
from api.speech.audio_jobs import queue_episode
from api.speech.catalogue import queue_catalogue

FILES = sorted((Path(__file__).resolve().parent.parent.parent / "samples").glob("*.json"))
FILE = next(file for file in FILES if file.stem == "first-change")

# A blank sentence could be published for good, with no word for a position to point to.
Filled = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Passage(Strict):
    id: str
    heading: str
    text: str
    page: int | None = None


class Source(Strict):
    id: str
    title: str
    url: str | None = None
    passages: list[Passage]


class Link(Strict):
    id: str
    label: str
    url: str
    segment: str


class Segment(Strict):
    id: str
    speaker: str
    # Each is the sentence, then the passages it rests on.
    sentences: list[Annotated[list[Filled], Field(min_length=1)]] = Field(min_length=1)


class Line(Strict):
    speaker: str
    origin: Literal["acknowledgement", "answer", "bridge"]
    sentences: list[Annotated[list[Filled], Field(min_length=1)]] = Field(min_length=1)


class PreparedAnswer(Strict):
    """Wordings of one question, and what the hosts say (M3.14)."""

    asks: list[Filled] = Field(min_length=1)
    kind: Literal["answered", "not_covered", "slow", "text_only", "failed"] = "answered"
    suggest: bool = False
    lines: list[Line] = []


class Chapter(Strict):
    title: str
    segments: list[Segment] = Field(min_length=1)


class Sample(Strict):
    about: str
    slug: str
    title: str
    voices: dict[str, str]
    sources: list[Source]
    links: list[Link]
    chapters: list[Chapter] = Field(min_length=1)
    answers: list[PreparedAnswer] = []


def read(file: Path = FILE) -> Sample:
    sample = Sample.model_validate_json(file.read_text(encoding="utf-8"))
    segments = [segment for chapter in sample.chapters for segment in chapter.segments]
    names = [segment.id for segment in segments]
    passages = {passage.id for source in sample.sources for passage in source.passages}
    lines = [line for answer in sample.answers for line in answer.lines]
    cited = {name for s in [*segments, *lines] for sentence in s.sentences for name in sentence[1:]}
    if len(names) != len(set(names)):
        raise ValueError("Two segments share a name.")
    if unknown := cited - passages:
        raise ValueError(f"No such passage: {sorted(unknown)}")
    if unknown := {line.speaker for line in [*segments, *lines]} - sample.voices.keys():
        raise ValueError(f"No voice for {sorted(unknown)}")
    if unknown := {link.segment for link in sample.links} - set(names):
        raise ValueError(f"A link names a missing segment: {sorted(unknown)}")
    first = sample.chapters[0].segments[0].sentences[0][0]
    if "AI-generated" not in first:
        raise ValueError("The first spoken line must say that the episode is AI-generated.")
    asks = [plain(ask) for answer in sample.answers for ask in answer.asks]
    if len(asks) != len(set(asks)):
        raise ValueError("Two answers have the same question.")
    for answer in sample.answers:
        origins = [line.origin for line in answer.lines]
        insertable = answer.kind in ("answered", "slow")
        if insertable and re.fullmatch("a{1,2}b+c", "".join(ORIGINS[o] for o in origins)) is None:
            raise ValueError("An answer needs an opening, what the hosts say, and a way back.")
    return sample


ORIGINS = {"acknowledgement": "a", "answer": "b", "bridge": "c"}


def _sentences(lines: list[list[str]]) -> list[dict[str, object]]:
    return [
        {"id": f"s{n}", "words": sentence[0].split(), "citations": sentence[1:]}
        for n, sentence in enumerate(lines, 1)
    ]


def _id(*parts: str) -> UUID:
    return uuid5(NAMESPACE_URL, "citecast:sample:" + ":".join(parts))


def load(connection: Connection, sample: Sample, *, publish: bool = True) -> UUID:
    """Adds the sample, or finds it if this exact version is already there."""

    def add(table: str, **row: object) -> None:
        names = ", ".join(row)
        marks = ", ".join(f":{name}" for name in row)
        # Table and column names come from this file only.
        connection.execute(text(f"insert into {table} ({names}) values ({marks})"), row)  # noqa: S608

    stored = sample.model_dump_json(include={"title", "voices", "chapters", "sources", "answers"})
    content = hashlib.sha256(stored.encode()).hexdigest()
    episode = _id(sample.slug)
    connection.execute(text("select pg_advisory_xact_lock(hashtext(:e))"), {"e": str(episode)})
    query = text("select number, id from episode_version where episode_id = :id order by number")
    versions = connection.execute(query, {"id": episode}).all()
    number = versions[-1].number if versions else 0
    # Compared with the newest only, so going back to an older text publishes it again.
    if versions and versions[-1].id == _id(sample.slug, str(number), content):
        return versions[-1].id

    number += 1
    version = _id(sample.slug, str(number), content)
    master = _id(str(version), "master")
    answers: list[dict[str, object]] = []
    for answer_number, answer in enumerate(sample.answers):
        lines = [_id(str(version), "answer", str(answer_number), str(n)) for n in range(9)]
        for line_id, line in zip(lines, answer.lines, strict=False):
            add(
                "segment_version",
                id=line_id,
                segment_id=line_id,
                number=1,
                speaker_id=line.speaker,
                origin=line.origin,
                sentences=json.dumps(_sentences(line.sentences)),
            )
        answers.append(
            {
                "asks": answer.asks,
                "kind": answer.kind,
                "suggest": answer.suggest,
                "lines": [str(line_id) for line_id in lines[: len(answer.lines)]],
            }
        )
    extra = {
        "about": sample.about,
        "sources": [source.model_dump() for source in sample.sources],
        "answers": answers,
    }
    add(
        "episode_version",
        id=version,
        episode_id=episode,
        number=number,
        title=sample.title,
        sample=json.dumps(extra),
    )
    add("branch", id=master, episode_version_id=version, voices=json.dumps(sample.voices))
    keys = iter(first_keys(sum(len(chapter.segments) for chapter in sample.chapters)))
    for chapter_number, chapter in enumerate(sample.chapters, 1):
        add("chapter", episode_version_id=version, number=chapter_number, title=chapter.title)
        for segment in chapter.segments:
            sentences = _sentences(segment.sentences)
            line = _id(str(version), segment.id)
            add(
                "segment_version",
                id=line,
                segment_id=_id(sample.slug, segment.id),
                number=number,
                speaker_id=segment.speaker,
                origin="script",
                sentences=json.dumps(sentences),
            )
            add(
                "playlist_item",
                id=_id(str(version), "item", segment.id),
                branch_id=master,
                episode_version_id=version,
                order_key=next(keys),
                chapter=chapter_number,
                segment_version_id=line,
                first_sentence=0,
                end_sentence=len(sentences),
            )
    if publish:
        query = "update episode_version set published_at = now() where id = :id"
        connection.execute(text(query), {"id": version})
    return version


def main() -> int:
    for file in FILES:
        sample = read(file)
        with engine().begin() as connection:
            version = load(connection, sample, publish=False)
            queue_catalogue(connection)
        # Queued after the voices' own lines, so voices can be chosen once the episode is there.
        with engine().begin() as connection:
            queue_episode(connection, version)
        print(f"Sample episode loaded: {sample.title} ({version})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
