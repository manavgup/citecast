"""Small rows for database tests."""

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, text


def insert(db: Connection, table: str, **values: Any) -> UUID:
    """Inserts one row. The table and column names come from test code only."""
    key = uuid4()
    row = {k: json.dumps(v) if isinstance(v, dict | list) else v for k, v in values.items()}
    if table not in ("chapter", "branch_event", "listening_progress"):
        row["id"] = key
    names = ", ".join(row)
    marks = ", ".join(f":{name}" for name in row)
    db.execute(text(f"insert into {table} ({names}) values ({marks})"), row)
    return key


def segment(db: Connection, **values: Any) -> UUID:
    words = [{"id": f"s{n}", "words": ["Hello."], "citations": []} for n in range(3)]
    row = {"segment_id": uuid4(), "number": 1, "speaker_id": "host_a", "origin": "script"}
    return insert(db, "segment_version", **(row | {"sentences": words} | values))


def question(db: Connection, branch: UUID, anchor: UUID, **values: Any) -> UUID:
    row = {
        "branch_id": branch,
        "request_id": uuid4(),
        "request_hash": "h",
        "anchor_segment_version_id": anchor,
        "anchor_sentence_id": "s1",
        "anchor_word": 0,
        "input": "text",
        "state": "captured",
    }
    return insert(db, "question", **(row | values))


def item(db: Connection, branch: UUID, segment_version: UUID, **values: Any) -> UUID:
    version = "select episode_version_id from branch where id = :id"
    row = {
        "branch_id": branch,
        "episode_version_id": db.execute(text(version), {"id": branch}).scalar_one(),
        "order_key": "m",
        "chapter": 1,
        "segment_version_id": segment_version,
        "first_sentence": 0,
        "end_sentence": 3,
    }
    return insert(db, "playlist_item", **(row | values))


@dataclass(frozen=True)
class Episode:
    version: UUID
    master: UUID
    copy: UUID
    segment: UUID
    master_item: UUID
    copy_item: UUID


def episode(db: Connection, *, published: bool) -> Episode:
    version = insert(db, "episode_version", episode_id=uuid4(), number=1, title="Sample")
    insert(db, "chapter", episode_version_id=version, number=1, title="One")
    voices = {"host_a": "warm", "host_b": "bright"}
    master = insert(db, "branch", episode_version_id=version, voices=voices)
    copy = insert(db, "branch", episode_version_id=version, voices=voices, listener_id=uuid4())
    line = segment(db)
    rows = Episode(version, master, copy, line, item(db, master, line), item(db, copy, line))
    if published:
        db.execute(
            text("update episode_version set published_at = now() where id = :id"), {"id": version}
        )
    return rows
