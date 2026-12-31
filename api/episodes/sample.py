"""Loads the hand-written sample episode and publishes it. Safe to run again.

python -m api.episodes.sample

A published version never changes, so an edited sample is added as a new version. It has no audio
until the speech service exists (M4.7). The source passages stay in the sample file until documents
have tables (ES-04).
"""

import hashlib
import json
import sys
from pathlib import Path
from typing import Annotated
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, text

from api.database import engine
from api.playback.order_keys import first_keys

FILE = Path(__file__).resolve().parent.parent.parent / "samples" / "first-change.json"

# A blank sentence could be published for good, with no word for a position to point to.
Filled = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Passage(Strict):
    id: str
    heading: str
    text: str


class Source(Strict):
    id: str
    title: str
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


def read(file: Path = FILE) -> Sample:
    sample = Sample.model_validate_json(file.read_text(encoding="utf-8"))
    segments = [segment for chapter in sample.chapters for segment in chapter.segments]
    names = [segment.id for segment in segments]
    passages = {passage.id for source in sample.sources for passage in source.passages}
    cited = {name for s in segments for sentence in s.sentences for name in sentence[1:]}
    if len(names) != len(set(names)):
        raise ValueError("Two segments share a name.")
    if unknown := cited - passages:
        raise ValueError(f"No such passage: {sorted(unknown)}")
    if unknown := {segment.speaker for segment in segments} - sample.voices.keys():
        raise ValueError(f"No voice for {sorted(unknown)}")
    if unknown := {link.segment for link in sample.links} - set(names):
        raise ValueError(f"A link names a missing segment: {sorted(unknown)}")
    return sample


def _id(*parts: str) -> UUID:
    return uuid5(NAMESPACE_URL, "citecast:sample:" + ":".join(parts))


def load(connection: Connection, sample: Sample) -> UUID:
    """Adds and publishes the sample, or finds it if this exact version is already there."""

    def add(table: str, **row: object) -> None:
        names = ", ".join(row)
        marks = ", ".join(f":{name}" for name in row)
        # Table and column names come from this file only.
        connection.execute(text(f"insert into {table} ({names}) values ({marks})"), row)  # noqa: S608

    stored = sample.model_dump_json(include={"title", "voices", "chapters"})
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
    add("episode_version", id=version, episode_id=episode, number=number, title=sample.title)
    add("branch", id=master, episode_version_id=version, voices=json.dumps(sample.voices))
    keys = iter(first_keys(sum(len(chapter.segments) for chapter in sample.chapters)))
    for chapter_number, chapter in enumerate(sample.chapters, 1):
        add("chapter", episode_version_id=version, number=chapter_number, title=chapter.title)
        for segment in chapter.segments:
            sentences = [
                {"id": f"s{n}", "words": sentence[0].split(), "citations": sentence[1:]}
                for n, sentence in enumerate(segment.sentences, 1)
            ]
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
    publish = "update episode_version set published_at = now() where id = :id"
    connection.execute(text(publish), {"id": version})
    return version


def main() -> int:
    sample = read()
    with engine().begin() as connection:
        version = load(connection, sample)
    print(f"Sample episode ready: {sample.title} ({version})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
