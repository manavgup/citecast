"""Reviewing, approving, publishing and withdrawing (ES-07 section 8)."""

from collections.abc import Callable
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import Field, model_validator
from sqlalchemy import Connection, text

from api.access.sign_in import Listener
from api.database import engine
from api.playback.branches import NotFoundError
from api.review import access, approvals, lines, versions
from api.review.access import Open, Role, open_version
from api.writing import plan
from api.writing.making import NotAllowedError
from api.writing.routes import NOT_FOUND, Strict, Words, conflict

router = APIRouter()


class Approve(Strict):
    kind: Literal["outline", "script", "publication"]
    hash: str = Field(max_length=64)
    audience: Literal["me", "shared"] | None = None

    @model_validator(mode="after")
    def _only_publication_has_an_audience(self) -> "Approve":
        if (self.kind == "publication") != (self.audience is not None):
            raise ValueError
        return self


class Sentence(Strict):
    text: Annotated[Words, Field(min_length=1, max_length=1000)]
    citations: list[UUID] = Field(default=[], max_length=50)


class Edit(Strict):
    sentences: list[Sentence] = Field(min_length=1, max_length=20)


class Overrule(Strict):
    why: Annotated[Words, Field(min_length=1, max_length=1000)]


class Seen(Strict):
    lines: list[UUID] = Field(max_length=2000)


class Settle(Strict):
    settled: Literal["both", "a", "b"]


class People(Strict):
    people: dict[str, Role] = Field(max_length=200)


class NewVersion(Strict):
    why: Literal["correct", "documents"]


def _do[T](what: Callable[[Connection], T]) -> T:
    try:
        with engine().begin() as connection:
            return what(connection)
    except NotFoundError:
        raise NOT_FOUND from None
    except NotAllowedError as error:
        raise conflict(error) from None


def _review[T](version: UUID, person: UUID, what: Callable[[Connection, Open], T]) -> T:
    """Something that the owner and the reviewers may do."""
    return _do(lambda connection: what(connection, open_version(connection, version, person)))


@router.post("/episode-versions/{version}/approvals", status_code=204)
def approve(version: UUID, body: Approve, listener: Listener) -> None:
    _review(
        version, listener, lambda c, e: approvals.give(c, e, body.kind, body.hash, body.audience)
    )


@router.get("/episode-versions/{version}/script")
def script(version: UUID, listener: Listener) -> dict[str, Any]:
    """Lines with their state, sources and sound, cut lines, and the present hashes."""

    def read(connection: Connection, episode: Open) -> dict[str, Any]:
        return lines.script(connection, episode) | {
            "hashes": approvals.hashes(connection, version),
            "approvals": {
                one.kind: one.shown() for one in reversed(approvals.counting(connection, version))
            },
        }

    return _review(version, listener, read)


@router.post("/episode-versions/{version}/lines/{line}/approve", status_code=204)
def approve_line(version: UUID, line: UUID, listener: Listener) -> None:
    _review(version, listener, lambda c, e: lines.approve(c, e, line))


@router.post("/episode-versions/{version}/lines/{line}/cut", status_code=204)
def cut_line(version: UUID, line: UUID, listener: Listener) -> None:
    _review(version, listener, lambda c, e: lines.cut_line(c, e, line))


@router.post("/episode-versions/{version}/lines/{line}/overrule", status_code=204)
def overrule(version: UUID, line: UUID, body: Overrule, listener: Listener) -> None:
    _review(version, listener, lambda c, e: lines.overrule(c, e, line, body.why))


@router.put("/episode-versions/{version}/lines/{line}", status_code=202)
def edit_line(version: UUID, line: UUID, body: Edit, listener: Listener) -> dict[str, UUID]:
    wording = [lines.Wording(one.text, tuple(one.citations)) for one in body.sentences]
    return {"line": _review(version, listener, lambda c, e: lines.edit(c, e, line, wording))}


@router.post("/episode-versions/{version}/chapters/{number}/approve")
def approve_chapter(version: UUID, number: int, body: Seen, listener: Listener) -> dict[str, int]:
    return {
        "approved": _review(
            version, listener, lambda c, e: lines.approve_rest(c, e, number, body.lines)
        )
    }


@router.delete("/episode-versions/{version}/chapters/{number}", status_code=204)
def remove_chapter(version: UUID, number: int, listener: Listener) -> None:
    """Only one that the model refused. Whoever removes it approves the shorter outline."""

    def remove(connection: Connection) -> None:
        episode = open_version(connection, version, listener, owner_only=True)
        plan.remove_refused(
            connection, version, number, lambda: approvals.approve_shorter(connection, episode)
        )

    _do(remove)


@router.post("/conflicts/{key}", status_code=204)
def settle(key: UUID, body: Settle, listener: Listener) -> None:
    def choose(connection: Connection) -> None:
        query = "select episode_version_id from conflict where id = :id"
        version = connection.execute(text(query), {"id": key}).scalar_one_or_none()
        if version is None:
            raise NotFoundError
        open_version(connection, version, listener, owner_only=True)
        plan.settle_conflict(connection, key, body.settled, listener)

    _do(choose)


@router.put("/episodes/{episode}/people", status_code=204)
def set_people(episode: UUID, body: People, listener: Listener) -> None:
    _do(lambda c: access.set_people(c, episode, listener, body.people))


@router.post("/episodes/{episode}/versions", status_code=201)
def add_version(episode: UUID, body: NewVersion, listener: Listener) -> dict[str, UUID]:
    return {
        "episode_version_id": _do(lambda c: versions.new_version(c, episode, listener, body.why))
    }


@router.post("/episodes/{episode}/withdraw", status_code=204)
def withdraw(episode: UUID, listener: Listener) -> None:
    _do(lambda c: access.withdraw(c, episode, listener))


@router.post("/episodes/{episode}/restore", status_code=204)
def restore(episode: UUID, listener: Listener) -> None:
    _do(lambda c: access.restore(c, episode, listener))
