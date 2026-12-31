"""Tells a player that its copy has changed, or that a question has moved on (ES-02 section 8).

An event is a notice with the new version. The player then loads the playlist, so a lost event can
never leave it with a wrong one (decision D31).
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import UUID

from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from api.database import engine
from api.playback.branches import NotFoundError, own_branch

SIGN_IN_SECONDS = 10.0  # how long updates can go on after signing out
LOOK_SECONDS = 0.5
# A quiet connection still sends something, so that a dead one is noticed.
QUIET_SECONDS = 15.0
# The player connects again after this. That also ends connections nobody listens to.
LONGEST_SECONDS = 300.0

Seen = dict[str, str]


def message(kind: str, data: dict[str, Any], number: int | None = None) -> str:
    """One server-sent event. Only a change to the copy has a number, so only it is replayed."""
    head = f"id: {number}\n" if number is not None else ""
    return f"{head}event: {kind}\ndata: {json.dumps(data)}\n\n"


def look(
    branch: UUID, listener: UUID, version: int, states: Seen | None
) -> tuple[list[str], int, Seen]:
    """What is new since the version and question states the player has seen."""
    with engine().connect() as connection:
        own_branch(connection, branch, listener)
        changes = connection.execute(
            text("""
                select branch_version, kind from branch_event
                where branch_id = :b and branch_version > :v order by branch_version
            """),
            {"b": branch, "v": version},
        ).all()
        rows = connection.execute(
            text("select id, state from question where branch_id = :b"), {"b": branch}
        ).all()
    found = [message("change", {"version": n, "kind": kind}, n) for n, kind in changes]
    now = {str(key): state for key, state in rows}
    if states is not None:
        found += [
            message("question", {"question_id": key, "state": state})
            for key, state in now.items()
            if states.get(key) != state
        ]
    return found, (changes[-1].branch_version if changes else version), now


async def stream(
    branch: UUID, listener: UUID, version: int, signed_in: Callable[[], bool] = lambda: True
) -> AsyncIterator[str]:
    started = spoke = time.monotonic()
    states: Seen | None = None
    check_at = started
    # The page starts to receive at once, instead of after the first change.
    yield ": connected\n\n"
    while time.monotonic() - started < LONGEST_SECONDS:
        # Signing out ends it too, and so does a sign-in that runs out.
        if time.monotonic() >= check_at:
            if not await run_in_threadpool(signed_in):
                return
            check_at = time.monotonic() + SIGN_IN_SECONDS
        try:
            found, version, states = await run_in_threadpool(
                look, branch, listener, version, states
            )
        except NotFoundError:
            return
        for one in found:
            yield one
        if found:
            spoke = time.monotonic()
        elif time.monotonic() - spoke >= QUIET_SECONDS:
            spoke = time.monotonic()
            yield ": still here\n\n"
        await asyncio.sleep(LOOK_SECONDS)
