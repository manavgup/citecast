"""Asking, answering, cancelling and removing (ES-02 sections 6 and 7)."""

import hashlib
import json
from collections.abc import Sequence
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.models.contract import ModelError
from api.models.settings import model
from api.playback import operations
from api.playback.branches import (
    NotFoundError,
    add_event,
    current_branch,
    own_branch,
    read_playlist,
    save_items,
)
from api.playback.model import Item, Position, Question
from api.speech.renders import without_audio

State = Literal[
    "captured",
    "preparing",
    "inserted",
    "not_covered",
    "text_only",
    "cancelled",
    "failed",
    "removed",
]
# ES-02 section 6. Anything not listed is refused.
MOVES: dict[State, tuple[State, ...]] = {
    "captured": ("preparing", "cancelled", "failed"),
    "preparing": ("inserted", "not_covered", "text_only", "cancelled", "failed"),
    "inserted": ("removed",),
    "text_only": ("preparing", "removed"),
    "failed": ("preparing",),
    "not_covered": (),
    "cancelled": (),
    "removed": (),
}
STUCK = "2 minutes"
# The player sends one at a time. A second device may send one too.
MOST_WAITING = 3
# So that one person cannot use up a model that everyone shares (ES-10 section 10).
MOST_IN_AN_HOUR = 60


class RequestIdReusedError(Exception):
    pass


class TooManyWaitingError(Exception):
    """One question is prepared at a time (ES-01 section 4). The player keeps the others."""


class RefusedError(Exception):
    """Live questions are off for this episode, no model is set, or too many were asked."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class NotAllowedError(Exception):
    """The question cannot make this move from the state it is in."""

    def __init__(self, state: State) -> None:
        super().__init__(f"The question is {state}")
        self.state = state


class AudioMissingError(Exception):
    """An answer without finished audio must never be inserted (BRN-003)."""


def move(
    connection: Connection,
    question: UUID,
    to: State,
    result: dict[str, Any] | None = None,
    *,
    only_from: State | None = None,
) -> bool:
    """Changes the state if section 6 allows it. False, and no change, if it does not."""
    allowed = [
        state
        for state, next_states in MOVES.items()
        if to in next_states and only_from in (None, state)
    ]
    done = connection.execute(
        text("""
            update question set state = :to, changed_at = now(),
                   result = coalesce(cast(:result as jsonb), result)
            where id = :id and state = any(:allowed)
        """),
        {
            "id": question,
            "to": to,
            "allowed": allowed,
            "result": json.dumps(result) if result is not None else None,
        },
    )
    return done.rowcount == 1


def ask(
    connection: Connection,
    branch: UUID,
    listener: UUID,
    seen: int,
    request: UUID,
    kind: Literal["text", "voice"],
    words: str,
    anchor: Position,
    parent: UUID | None,
) -> tuple[UUID, bool]:
    """Stores a question. Returns its ID, and whether it is new."""
    row = own_branch(connection, branch, listener, lock=True)
    content = [kind, words, str(anchor.segment_version_id), anchor.sentence_id, anchor.word]
    digest = hashlib.sha256(json.dumps([*content, str(parent)]).encode()).hexdigest()
    earlier = connection.execute(
        text("select id, request_hash from question where branch_id = :b and request_id = :r"),
        {"b": branch, "r": request},
    ).one_or_none()
    if earlier:
        if earlier.request_hash != digest:
            raise RequestIdReusedError
        return earlier.id, False
    if row.version != seen:
        current_branch(connection, branch, listener, seen)
    if (state := asking(connection, row.episode_version_id)) != "on":
        raise RefusedError("questions_off" if state == "off" else "no_model")
    _not_too_many(connection, listener)
    give_up_stuck(connection, branch)
    waiting = """
        select count(*) from question where branch_id = :b and state in ('captured', 'preparing')
    """
    if connection.execute(text(waiting), {"b": branch}).scalar_one() >= MOST_WAITING:
        raise TooManyWaitingError
    playlist = read_playlist(connection, branch)
    new = Question(uuid4(), _now(connection), anchor)
    # A question asked during an answer is a follow-up to it, whatever the player says.
    during = operations.question_at(playlist, new)
    parent = during or parent
    if parent is not None and playlist.question(parent) is None:
        raise operations.ParentNotFoundError
    connection.execute(
        text("""
            insert into question (id, branch_id, request_id, request_hash, parent_question_id,
              anchor_segment_version_id, anchor_sentence_id, anchor_word, input, text, state)
            values (:id, :branch, :request, :hash, :parent, :segment, :sentence, :word, :input,
              :text, 'captured')
        """),
        {
            "id": new.id,
            "branch": branch,
            "request": request,
            "hash": digest,
            "parent": parent,
            "segment": anchor.segment_version_id,
            "sentence": anchor.sentence_id,
            "word": anchor.word,
            "input": kind,
            "text": words,
        },
    )
    return new.id, True


def asking(connection: Connection, version: UUID) -> Literal["on", "off", "no_model"]:
    """Whether this episode takes questions. The samples have answers of their own."""
    query = """
        select e.live_questions from episode_version v join episode e on e.id = v.episode_id
        where v.id = :id
    """
    on = connection.execute(text(query), {"id": version}).scalar_one_or_none()
    if on is None:
        return "on"
    try:
        model()
    except ModelError:
        return "no_model" if on else "off"
    return "on" if on else "off"


def _not_too_many(connection: Connection, listener: UUID) -> None:
    query = """
        select count(*) filter (where q.created_at > now() - interval '1 hour')
          + coalesce(sum(q.retries) filter (where q.changed_at > now() - interval '1 hour'), 0)
        from question q join branch b on b.id = q.branch_id where b.listener_id = :listener
    """
    if connection.execute(text(query), {"listener": listener}).scalar_one() >= MOST_IN_AN_HOUR:
        raise RefusedError("too_many_questions")


def _now(connection: Connection) -> Any:
    return connection.execute(text("select now()")).scalar_one()


def insert_answer(
    connection: Connection,
    question: UUID,
    answer: operations.Answer,
    result: dict[str, Any] | None = None,
) -> bool:
    """Steps 1 to 7 of section 7.3, in the caller's transaction.

    False, and no change, if the question is no longer waiting, for example after a cancel.
    """
    owner = connection.execute(
        text("select branch_id from question where id = :id"), {"id": question}
    ).scalar_one()
    connection.execute(text("select 1 from branch where id = :id for update"), {"id": owner})
    row = connection.execute(
        text("select * from question where id = :id for update"), {"id": question}
    ).one()
    if row.state != "preparing":
        return False
    if without_audio(connection, [segment.id for segment in answer.segments]):
        raise AudioMissingError
    before = read_playlist(connection, owner)
    asked = Question(
        row.id,
        row.created_at,
        Position(row.anchor_segment_version_id, row.anchor_sentence_id, row.anchor_word),
        row.input == "voice",
        row.parent_question_id,
    )
    after = operations.insert(before, asked, answer)
    save_items(connection, owner, before.items, after.items)
    move(connection, question, "inserted", result)
    old = {item.id for item in before.items}
    payload = {
        "question_id": str(question),
        "item_ids": [str(item.id) for item in after.items if item.id not in old],
        "replaced_item_ids": [str(key) for key in old - {item.id for item in after.items}],
    }
    add_event(connection, owner, "insert", payload)
    return True


def own_question(connection: Connection, question: UUID, listener: UUID) -> Any:
    row = connection.execute(
        text("""
            select q.* from question q join branch b on b.id = q.branch_id
            where q.id = :id and b.listener_id = :listener
              and may_hear(b.episode_version_id, :listener)
        """),
        {"id": question, "listener": listener},
    ).one_or_none()
    if row is None:
        raise NotFoundError
    return row


def give_up_stuck(connection: Connection, branch: UUID) -> None:
    """A question that nothing finished in time fails, so the listener can try again."""
    connection.execute(
        text(f"""
            update question set state = 'failed', changed_at = now()
            where branch_id = :branch and state in ('captured', 'preparing')
              and changed_at < now() - interval '{STUCK}'
        """),  # noqa: S608 - a fixed length of time
        {"branch": branch},
    )


def cancel(connection: Connection, question: UUID, listener: UUID) -> State:
    """The state afterwards. A cancel that comes too late changes nothing (section 6)."""
    row = own_question(connection, question, listener)
    own_branch(connection, row.branch_id, listener, lock=True)
    if move(connection, question, "cancelled"):
        return "cancelled"
    return own_question(connection, question, listener).state


def retry(connection: Connection, question: UUID, listener: UUID) -> None:
    row = own_question(connection, question, listener)
    branch = own_branch(connection, row.branch_id, listener, lock=True)
    if (now := asking(connection, branch.episode_version_id)) != "on":
        raise RefusedError("questions_off" if now == "off" else "no_model")
    _not_too_many(connection, listener)
    state = own_question(connection, question, listener).state
    if state not in ("failed", "text_only") or not move(connection, question, "preparing"):
        raise NotAllowedError(state)
    query = "update question set retries = retries + 1 where id = :id"
    connection.execute(text(query), {"id": question})


def remove(
    connection: Connection, question: UUID, listener: UUID, seen: int, include_followups: bool
) -> int:
    row = own_question(connection, question, listener)
    current_branch(connection, row.branch_id, listener, seen)
    row = own_question(connection, question, listener)
    if row.state == "text_only":
        # It was never in the playlist, so the version does not change.
        move(connection, question, "removed")
        return seen
    if row.state != "inserted":
        raise NotAllowedError(row.state)
    before = read_playlist(connection, row.branch_id)
    after = operations.remove(before, question, include_followups=include_followups)
    save_items(connection, row.branch_id, before.items, after.items)
    _move_places(connection, row.branch_id, before.items, after.items)
    kept = {q.id for q in after.questions}
    gone = [q.id for q in before.questions if q.id not in kept]
    for removed in gone:
        move(connection, removed, "removed")
    _drop_waiting(connection, gone)
    return add_event(
        connection, row.branch_id, "remove", {"question_ids": [str(key) for key in gone]}
    )


def _move_places(
    connection: Connection, branch: UUID, before: Sequence[Item], after: Sequence[Item]
) -> None:
    """A place saved in a removed answer moves to the script after it (ES-01 section 7)."""
    kept = {item.segment.id for item in after}
    gone = [n for n, item in enumerate(before) if item.segment.id not in kept]
    following = [item for item in before[gone[-1] + 1 :] if item.segment.id in kept]
    target = following[0] if following else after[-1]
    sentence = target.sentences[0 if following else -1]
    connection.execute(
        text("""
            update listening_progress set segment_version_id = :segment, sentence_id = :sentence,
                   word = 0
            where branch_id = :branch and segment_version_id = any(:gone)
        """),
        {
            "branch": branch,
            "segment": target.segment.id,
            "sentence": sentence.id,
            "gone": [before[n].segment.id for n in gone],
        },
    )


def _drop_waiting(connection: Connection, parents: Sequence[UUID]) -> None:
    """A follow-up still being prepared has nowhere to go once its parent is removed."""
    query = "select id from question where parent_question_id = any(:ids)"
    for child in connection.execute(text(query), {"ids": list(parents)}).scalars().all():
        move(connection, child, "cancelled")
