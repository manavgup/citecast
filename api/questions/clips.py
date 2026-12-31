"""Recordings of spoken questions (ES-10 section 11).

The recording is in one column of the database, and goes in the transaction that stores its text.
The whole row goes after 10 minutes, whatever happened.
"""

import re
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.database import engine
from api.playback.branches import NotFoundError, own_branch
from api.playback.questions import MOST_WAITING, RefusedError, TooManyWaitingError, asking
from api.speech.contract import RejectedError
from api.speech.hear import Heard, can_hear, hear
from api.writing import making
from api.writing.checks import NEGATIVE, content
from workers.queue import Commit, add_job

KEPT_SECONDS = 600
# Words of a question that documents need not have.
ASKING = content(
    "many much long often mean means explain tell know happens happen difference please"
)


def add(connection: Connection, branch: UUID, listener: UUID, clip: bytes) -> UUID:
    row = own_branch(connection, branch, listener, lock=True)
    if (state := asking(connection, row.episode_version_id)) != "on":
        raise RefusedError("questions_off" if state == "off" else "no_model")
    if not can_hear():
        raise RefusedError("voice_off")
    # In all of this listener's copies, because everybody's questions share one worker.
    connection.execute(text("select 1 from listener where id = :id for update"), {"id": listener})
    waiting = """
        select count(*) from voice_clip c join branch b on b.id = c.branch_id
        where b.listener_id = :id and c.state = 'listening'
    """
    if connection.execute(text(waiting), {"id": listener}).scalar_one() >= MOST_WAITING:
        raise TooManyWaitingError
    key = uuid4()
    connection.execute(
        text("""
            insert into voice_clip (id, branch_id, audio, state)
            values (:id, :branch, :audio, 'listening')
        """),
        {"id": key, "branch": branch, "audio": clip},
    )
    payload = {"clip_id": str(key)}
    add_job(connection, "live", "hear_clip", payload, key=f"hear:{key}")
    add_job(connection, "live", "forget_clip", payload, key=f"forget:{key}", delay=KEPT_SECONDS)
    return key


def read(connection: Connection, clip: UUID, listener: UUID) -> Any:
    row = connection.execute(
        text("""
            select c.id, c.state, c.text from voice_clip c join branch b on b.id = c.branch_id
            where c.id = :id and b.listener_id = :listener
              and may_hear(b.episode_version_id, :listener)
        """),
        {"id": clip, "listener": listener},
    ).one_or_none()
    if row is None:
        raise NotFoundError
    return row


def forget(connection: Connection, clip: UUID) -> None:
    connection.execute(text("delete from voice_clip where id = :id"), {"id": clip})


def forget_clip(payload: dict[str, Any]) -> Commit:
    return lambda connection: forget(connection, UUID(payload["clip_id"]))


def hear_clip(payload: dict[str, Any]) -> Commit:
    clip = UUID(payload["clip_id"])
    with engine().connect() as connection:
        row = connection.execute(
            text("""
                select c.audio, b.episode_version_id from voice_clip c
                join branch b on b.id = c.branch_id where c.id = :id and c.state = 'listening'
            """),
            {"id": clip},
        ).one_or_none()
    if row is None:
        # Cancelled, or done before.
        return lambda _: None
    try:
        heard = hear(bytes(row.audio))
    except RejectedError:
        return lambda c: save(c, clip, "failed")
    if not heard.text:
        return lambda c: save(c, clip, "nothing_heard")
    state = "heard" if _sure(heard, row.episode_version_id) else "unsure"
    # As long as a typed question may be.
    return lambda c: save(c, clip, state, heard.text[:1000])


def save(connection: Connection, clip: UUID, state: str, words: str | None = None) -> None:
    connection.execute(
        text("""
            update voice_clip set state = :state, text = :text, audio = null
            where id = :id and state = 'listening'
        """),
        {"id": clip, "state": state, "text": words},
    )


def _sure(heard: Heard, version: UUID) -> bool:
    """An engine that cannot tell is trusted only with words that the documents use too.

    A number or a "not" that was heard wrongly turns a question around, so those are always shown.
    """
    if heard.sure is not None:
        return heard.sure
    if re.search(r"\d", heard.text) or NEGATIVE.search(heard.text):
        return False
    with engine().connect() as connection:
        documents = making.documents_of(connection, version)
        known = content(" ".join(making.passages(connection, documents)))
    return content(heard.text) - ASKING <= known
