"""A listener's copy: opening it, reading it, and saving a change in one transaction (ES-02)."""

import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.playback.model import Item, Playlist, Position, Question
from api.playback.playlist import read_items


class NotFoundError(Exception):
    """It does not exist, or it is not this listener's. Nobody is told which."""


class StaleBranchError(Exception):
    def __init__(self, version: int) -> None:
        super().__init__(f"The current version is {version}")
        self.version = version


def open_branch(connection: Connection, version: UUID, listener: UUID) -> UUID:
    """The listener's copy, made on the first visit. It copies references, never audio."""
    master = connection.execute(
        text("""
            select b.id, b.voices from branch b
            join episode_version v on v.id = b.episode_version_id
            where v.id = :version and b.listener_id is null and may_hear(v.id, :listener)
        """),
        {"version": version, "listener": listener},
    ).one_or_none()
    if master is None:
        raise NotFoundError
    who = {"version": version, "listener": listener}
    made = connection.execute(
        text("""
            insert into branch (id, episode_version_id, listener_id, voices)
            values (:id, :version, :listener, :voices)
            on conflict (episode_version_id, listener_id) where listener_id is not null do nothing
            returning id
        """),
        who | {"id": uuid4(), "voices": json.dumps(master.voices)},
    ).scalar_one_or_none()
    if made is None:
        query = (
            "select id from branch where episode_version_id = :version and listener_id = :listener"
        )
        return connection.execute(text(query), who).scalar_one()
    connection.execute(
        text("""
            insert into playlist_item (id, branch_id, episode_version_id, order_key, chapter,
              segment_version_id, first_sentence, end_sentence)
            select gen_random_uuid(), :branch, episode_version_id, order_key, chapter,
              segment_version_id, first_sentence, end_sentence
            from playlist_item where branch_id = :master
        """),
        {"branch": made, "master": master.id},
    )
    return made


def own_branch(connection: Connection, branch: UUID, listener: UUID, *, lock: bool = False) -> Any:
    """Also asks whether this person may still hear the episode (ES-07 section 8)."""
    query = (
        "select id, episode_version_id, version, voices from branch"
        " where id = :id and may_hear(episode_version_id, :listener)"
    )
    row = connection.execute(
        text(f"{query} and listener_id = :listener{' for update' if lock else ''}"),
        {"id": branch, "listener": listener},
    ).one_or_none()
    if row is None:
        raise NotFoundError
    return row


def current_branch(connection: Connection, branch: UUID, listener: UUID, seen: int) -> Any:
    """Locks the copy, and refuses a change made to an older version of it (BRN-005)."""
    row = own_branch(connection, branch, listener, lock=True)
    if row.version != seen:
        raise StaleBranchError(row.version)
    return row


def read_playlist(connection: Connection, branch: UUID) -> Playlist:
    rows = connection.execute(
        text("""
            select id, created_at, anchor_segment_version_id, anchor_sentence_id, anchor_word,
                   input, parent_question_id
            from question where branch_id = :branch and state = 'inserted'
        """),
        {"branch": branch},
    )
    questions = tuple(
        Question(
            row.id,
            row.created_at,
            Position(row.anchor_segment_version_id, row.anchor_sentence_id, row.anchor_word),
            row.input == "voice",
            row.parent_question_id,
        )
        for row in rows
    )
    return Playlist(read_items(connection, branch), questions)


def save_items(
    connection: Connection, branch: UUID, before: Sequence[Item], after: Sequence[Item]
) -> None:
    """Writes only what is different. Items that stay keep their IDs."""
    old = {item.id: item for item in before}
    new = {item.id: item for item in after}
    if gone := [key for key in old if key not in new]:
        connection.execute(text("delete from playlist_item where id = any(:ids)"), {"ids": gone})
    moved = [i for i in after if i.id in old and i.order_key != old[i.id].order_key]
    if moved:
        # One statement, so that no two items share a key on the way.
        connection.execute(
            text("""
                update playlist_item i set order_key = n.key
                from unnest(cast(:ids as uuid[]), cast(:keys as text[])) as n(id, key)
                where i.id = n.id
            """),
            {"ids": [i.id for i in moved], "keys": [i.order_key for i in moved]},
        )
    added = [item for item in after if item.id not in old]
    if added:
        connection.execute(
            text("""
                insert into playlist_item (id, branch_id, episode_version_id, order_key, chapter,
                  segment_version_id, first_sentence, end_sentence, question_id)
                select :id, id, episode_version_id, :key, :chapter, :segment, :first, :end,
                  :question
                from branch where id = :branch
            """),
            [
                {
                    "id": item.id,
                    "branch": branch,
                    "key": item.order_key,
                    "chapter": item.chapter,
                    "segment": item.segment.id,
                    "first": item.first,
                    "end": item.end,
                    "question": item.question_id,
                }
                for item in added
            ],
        )


def add_event(connection: Connection, branch: UUID, kind: str, payload: dict[str, Any]) -> int:
    """Counts the version up by one, with one event for it (BRN-011)."""
    version = connection.execute(
        text("update branch set version = version + 1 where id = :id returning version"),
        {"id": branch},
    ).scalar_one()
    connection.execute(
        text(
            "insert into branch_event (branch_id, branch_version, kind, payload)"
            " values (:branch, :version, :kind, :payload)"
        ),
        {"branch": branch, "version": version, "kind": kind, "payload": json.dumps(payload)},
    )
    return version


def change_voices(
    connection: Connection, branch: UUID, listener: UUID, seen: int, voices: dict[str, str]
) -> int:
    """Items do not change. The caller asks for the audio that is missing."""
    row = current_branch(connection, branch, listener, seen)
    if voices.keys() != row.voices.keys():
        raise ValueError("Give a voice to every speaker, and to nobody else.")
    if len(set(voices.values())) != len(voices):
        raise ValueError("Two speakers cannot share a voice.")
    connection.execute(
        text("update branch set voices = :voices where id = :id"),
        {"id": branch, "voices": json.dumps(voices)},
    )
    return add_event(connection, branch, "voices", {"voices": voices})
