"""Making a podcast: choices, plan, progress, stop and continue (ES-06 section 10)."""

import re
from collections.abc import Callable
from dataclasses import asdict
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, text

from api.access.sign_in import Listener
from api.database import engine
from api.documents.library import own_collection
from api.documents.search import find
from api.models.contract import NoModelError, SettingsError
from api.models.settings import model
from api.playback.branches import NotFoundError
from api.playback.routes import playlist_of
from api.review import studio
from api.review.access import open_version, own_episode, withdraw
from api.speech import settings as speech
from api.speech.catalogue import hear_word
from api.speech.say import core
from api.storage import store
from api.writing import making, plan
from api.writing.choices import VOICES, choices
from api.writing.making import NotAllowedError, Wishes

router = APIRouter()
# What a voice reads without guessing: plain words, or letters with spaces between them.
RESPELLED = re.compile(r"[A-Za-z][A-Za-z'’ -]*")


def _storable(value: str) -> str:
    """PostgreSQL cannot hold a zero character, and half a surrogate pair is not text."""
    value.encode()
    if "\0" in value:
        raise ValueError
    return value


Words = Annotated[str, StringConstraints(strip_whitespace=True), AfterValidator(_storable)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Lengths(Strict):
    documents: list[UUID] = Field(max_length=200)
    persona: str


class NewEpisode(Strict):
    collection_id: UUID
    documents: list[UUID] = Field(max_length=200)
    takes_precedence: list[UUID] = []
    goal: Annotated[Words, Field(max_length=300)] = ""
    persona: str = "engineering"
    template: str = "explainer"
    tone: str = "conversational"
    request: Annotated[Words, Field(max_length=1000)] = ""
    voices: dict[str, str] = VOICES
    minutes: int = Field(ge=1, le=10_000)


class OutlineChapter(Strict):
    number: int
    title: Annotated[Words, Field(min_length=1, max_length=200)]


class Outline(Strict):
    title: Annotated[Words, Field(min_length=1, max_length=200)]
    chapters: list[OutlineChapter] = Field(max_length=500)


class Again(Strict):
    note: Annotated[Words, Field(max_length=1000)] = ""


class Pronunciation(Strict):
    word: Annotated[Words, Field(min_length=1, max_length=100)]
    say: Annotated[Words, Field(min_length=1, max_length=200)]


class HearWord(Pronunciation):
    voice: str = VOICES["host_a"]


class Search(Strict):
    text: Annotated[Words, Field(min_length=1, max_length=1000)]


NOT_FOUND = HTTPException(404, {"code": "not_found"})


def no(code: str, status: int = 422, **detail: Any) -> HTTPException:
    return HTTPException(status, {"code": code} | detail)


def conflict(error: NotAllowedError) -> HTTPException:
    """409: the request makes sense, but not for the podcast as it is now."""
    return no(error.code, 409, **error.detail)


@router.get("/studio/choices")
def get_choices(listener: Listener) -> dict[str, Any]:
    try:
        about = model().about()
        chosen = {"provider": about.provider, "model": about.model, "host": about.host}
    except NoModelError:
        chosen = {"provider": None, "problem": "none"}
    except SettingsError:
        # The error itself stays on this machine. "make model-check" shows it.
        chosen = {"provider": None, "problem": "settings"}
    every = choices()
    return {
        "personas": [
            {"id": name, "label": one.label, "about": one.about}
            for name, one in every.personas.items()
        ],
        "formats": [
            {"id": name, "label": one.label, "about": one.about}
            for name, one in every.formats.items()
        ],
        "tones": [{"id": name, "label": one.label} for name, one in every.tones.items()],
        "voices": [
            {"id": name, "label": label} for name, label in speech.settings().labels.items()
        ],
        "default_voices": VOICES,
        "model": chosen,
    }


@router.post("/collections/{collection}/lengths")
def get_lengths(collection: UUID, body: Lengths, listener: Listener) -> dict[str, Any]:
    if body.persona not in choices().personas:
        raise no("unknown_choice", field="persona")
    try:
        with engine().connect() as connection:
            found = making.lengths(connection, listener, collection, body.documents, body.persona)
    except NotFoundError:
        raise NOT_FOUND from None
    except (NoModelError, SettingsError):
        raise no("no_model", 409) from None
    except NotAllowedError as error:
        raise no(error.code) from None
    if found is None:
        raise no("too_little_text")
    return asdict(found)


@router.post("/episodes", status_code=202)
def create(body: NewEpisode, listener: Listener) -> dict[str, UUID]:
    every = choices()
    if len(body.goal) < 10:
        raise no("goal_missing")
    for field, known in (
        ("persona", every.personas),
        ("template", every.formats),
        ("tone", every.tones),
    ):
        if getattr(body, field) not in known:
            raise no("unknown_choice", field=field)
    voices = set(body.voices.values())
    if body.voices.keys() != VOICES.keys() or not voices <= speech.settings().voices.keys():
        raise no("voice_not_offered")
    if len(voices) < len(VOICES):
        raise no("same_voice")
    if not set(body.takes_precedence) <= set(body.documents):
        raise no("document_not_ready")
    wishes = Wishes(
        body.documents,
        body.takes_precedence,
        body.goal,
        body.persona,
        body.template,
        body.tone,
        body.request or None,
        body.voices,
        body.minutes,
    )
    try:
        with engine().begin() as connection:
            version = making.create(connection, listener, body.collection_id, wishes)
    except NotFoundError:
        raise NOT_FOUND from None
    except NotAllowedError as error:
        raise no(error.code, 409 if error.code == "no_model" else 422, **error.detail) from None
    return {"episode_version_id": version}


@router.delete("/episodes/{episode}", status_code=204)
def delete(episode: UUID, listener: Listener) -> None:
    """Only one that was never published. It is closed to everyone, and its row stays (ES-08)."""
    query = "select 1 from episode_version where episode_id = :id and published_at is not null"
    try:
        with engine().begin() as connection:
            own_episode(connection, episode, listener)
            if connection.execute(text(query), {"id": episode}).first():
                raise NotAllowedError("published")
            withdraw(connection, episode, listener)
    except NotFoundError:
        raise NOT_FOUND from None
    except NotAllowedError as error:
        raise conflict(error) from None


@router.get("/studio/episodes")
def get_podcasts(listener: Listener) -> dict[str, Any]:
    return {"episodes": studio.podcasts(listener)}


@router.get("/episode-versions/{version}/making")
def get_making(version: UUID, listener: Listener) -> dict[str, Any]:
    try:
        with engine().begin() as connection:
            return studio.progress(connection, open_version(connection, version, listener))
    except NotFoundError:
        raise NOT_FOUND from None


def _change(version: UUID, person: UUID, what: Callable[[Connection], None]) -> None:
    """Something that only the owner may do."""
    try:
        with engine().begin() as connection:
            episode = open_version(connection, version, person, owner_only=True)
            if episode.withdrawn:
                raise NotAllowedError("withdrawn")
            what(connection)
    except NotFoundError:
        raise NOT_FOUND from None
    except NotAllowedError as error:
        raise conflict(error) from None


@router.put("/episode-versions/{version}/outline", status_code=204)
def change_outline(version: UUID, body: Outline, listener: Listener) -> None:
    chapters = [(one.number, one.title) for one in body.chapters]
    _change(version, listener, lambda c: plan.change_outline(c, version, body.title, chapters))


@router.post("/episode-versions/{version}/outline/again", status_code=202)
def plan_again(version: UUID, body: Again, listener: Listener) -> None:
    _change(version, listener, lambda c: plan.plan_again(c, version, body.note or None))


@router.post("/episode-versions/{version}/stop", status_code=204)
def stop(version: UUID, listener: Listener) -> None:
    _change(version, listener, lambda c: making.stop(c, version))


@router.post("/episode-versions/{version}/continue", status_code=202)
def carry_on(version: UUID, listener: Listener) -> None:
    _change(version, listener, lambda c: making.carry_on(c, version))


def _sayable(body: Pronunciation) -> None:
    if len(body.word.split()) != 1 or core(body.word) != body.word:
        raise no("one_word")
    if not RESPELLED.fullmatch(body.say):
        raise no("plain_words")


@router.post("/pronunciations/listen")
def listen_to(body: HearWord, listener: Listener) -> dict[str, Any]:
    """Asked again until it is no longer `making`. Nothing is saved for the podcast."""
    _sayable(body)
    if body.voice not in speech.settings().voices:
        raise no("voice_not_offered")
    with engine().begin() as connection:
        state, file = hear_word(connection, body.word, body.say, body.voice)
    return {"state": state, "url": file and store().address(file, listener)}


@router.put("/collections/{collection}/pronunciations", status_code=204)
def pronounce(collection: UUID, body: Pronunciation, listener: Listener) -> None:
    _sayable(body)
    try:
        with engine().begin() as connection:
            own_collection(connection, collection, listener)
            making.save_pronunciation(connection, collection, listener, body.word, body.say)
    except NotFoundError:
        raise NOT_FOUND from None


@router.post("/episode-versions/{version}/search")
def search(version: UUID, body: Search, listener: Listener) -> dict[str, Any]:
    """Another passage for a sentence, only from the documents of this podcast."""
    try:
        with engine().connect() as connection:
            open_version(connection, version, listener)
            used = making.documents_of(connection, version)
            return {"passages": find(connection, used, body.text, 20)}
    except NotFoundError:
        raise NOT_FOUND from None


@router.get("/episode-versions/{version}/preview")
def preview(version: UUID, listener: Listener) -> dict[str, Any]:
    """The finished chapters of the master, in the form of a listener's playlist."""
    query = """
        select id, episode_version_id, version, voices from branch
        where episode_version_id = :id and listener_id is null
    """
    try:
        with engine().connect() as connection:
            open_version(connection, version, listener)
            row = connection.execute(text(query), {"id": version}).one()
            found = playlist_of(connection, row, listener)
            now = {one.number: one for one in making.chapters(connection, version)}
    except NotFoundError:
        raise NOT_FOUND from None
    done = {number for number, one in now.items() if one.fine and one.duration_ms is not None}
    for chapter in found["chapters"]:
        if chapter["number"] not in done:
            chapter["audio"] = None  # of older lines
    playable = {number for number, one in now.items() if one.fine}
    items = [i for i in found["items"] if i["chapter"] in playable and i["render"]]
    return found | {"items": items, "suggestions": [], "preview": True}
