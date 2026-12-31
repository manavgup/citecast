"""Adding, checking and searching a person's own documents (ES-04 section 8)."""

import re
from typing import Annotated, Any
from urllib.parse import unquote
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from api.access.sign_in import Listener
from api.database import engine
from api.documents import library, search
from api.documents.reader import LARGEST, RefusedFileError, kind_of
from api.playback.branches import NotFoundError
from api.review.access import uses, withdraw_uses
from api.storage import store

router = APIRouter()
FileName = Annotated[str, Header(alias="X-File-Name", max_length=1000)]
NOT_FOUND = HTTPException(404, {"code": "not_found"})


async def _whole(request: Request) -> bytes:
    """Stops as soon as the file is too large, whatever its length was said to be."""
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > LARGEST:
            raise HTTPException(413, {"code": "too_large"})
    return bytes(data)


def _plain_name(header: str) -> str:
    """Without folders, and without characters that cannot be stored or shown."""
    name = unquote(header, errors="replace").replace("\\", "/").rsplit("/", 1)[-1]
    return (
        re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", name).strip()[:200] or "Document"
    )


def _shown(row: Any) -> dict[str, Any]:
    return {"document_id": row.document_id, "version_id": row.id, "state": row.state}


@router.get("/collections")
def get_collections(listener: Listener) -> dict[str, Any]:
    with engine().begin() as connection:
        return {"collections": library.collections(connection, listener)}


@router.get("/collections/{collection}")
def get_collection(collection: UUID, listener: Listener) -> dict[str, Any]:
    try:
        with engine().begin() as connection:
            return library.own_collection(connection, collection, listener)
    except NotFoundError:
        raise NOT_FOUND from None


@router.post("/collections/{collection}/documents", status_code=202)
async def add_document(
    collection: UUID, request: Request, name: FileName, listener: Listener
) -> dict[str, Any]:
    data = await _whole(request)

    def add() -> dict[str, Any]:
        title = _plain_name(name)
        kind = kind_of(title, data)
        with engine().begin() as connection:
            row = library.add_document(connection, store(), listener, collection, title, kind, data)
            search.queue_embeddings(connection, row.id)
            return _shown(row)

    return await _refusing(add)


@router.post("/documents/{document}/versions", status_code=202)
async def add_version(
    document: UUID, request: Request, name: FileName, listener: Listener
) -> dict[str, Any]:
    data = await _whole(request)

    def add() -> dict[str, Any]:
        title = _plain_name(name)
        kind = kind_of(title, data)
        with engine().begin() as connection:
            row = library.add_version(connection, store(), listener, document, title, kind, data)
            return _shown(row)

    return await _refusing(add)


async def _refusing(add: Any) -> dict[str, Any]:
    try:
        return await run_in_threadpool(add)
    except RefusedFileError as refused:
        code = str(refused)
        raise HTTPException(413 if code == "too_large" else 422, {"code": code}) from None
    except NotFoundError:
        raise NOT_FOUND from None


@router.post("/document-versions/{version}/confirm", status_code=204)
def confirm(version: UUID, listener: Listener) -> None:
    try:
        with engine().begin() as connection:
            library.confirm(connection, version, listener)
    except NotFoundError:
        raise NOT_FOUND from None
    except library.NothingToConfirmError:
        raise HTTPException(409, {"code": "nothing_to_confirm"}) from None


@router.get("/documents/{document}/uses")
def get_uses(document: UUID, listener: Listener) -> dict[str, Any]:
    try:
        with engine().connect() as connection:
            library.own_document(connection, document, listener)
            return {"podcasts": uses(connection, document)}
    except NotFoundError:
        raise NOT_FOUND from None


@router.delete("/documents/{document}", status_code=204)
def delete(document: UUID, listener: Listener, withdraw: bool = False) -> None:
    """Its podcasts are withdrawn with it, so the person has to say that they know (DOC-010)."""
    try:
        with engine().begin() as connection:
            library.own_document(connection, document, listener)
            if not withdraw and uses(connection, document):
                raise HTTPException(409, {"code": "in_use"})
            withdraw_uses(connection, document)
            files = library.delete(connection, document, listener)
    except NotFoundError:
        raise NOT_FOUND from None
    for ref in files:
        with engine().begin() as connection:
            library.remove_file(connection, store(), ref)


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=1000, pattern=r"^[^\x00]*$")


@router.post("/collections/{collection}/search")
def find(collection: UUID, body: Search, listener: Listener) -> dict[str, Any]:
    try:
        with engine().connect() as connection:
            versions = library.usable_versions(connection, collection, listener)
            return {"passages": search.find(connection, versions, body.text, 20)}
    except NotFoundError:
        raise NOT_FOUND from None


def _with_original(found: dict[str, Any], listener: UUID) -> dict[str, Any]:
    """And a short-lived address of the original file."""
    return found | {"original": store().address(found.pop("file_ref"), listener)}


@router.get("/quotes/{quote}")
def get_quote(quote: UUID, listener: Listener) -> dict[str, Any]:
    """The source viewer's page, with the range to mark."""
    try:
        with engine().connect() as connection:
            found = library.quoted(connection, quote, listener)
    except NotFoundError:
        raise NOT_FOUND from None
    return _with_original(found, listener)


@router.get("/document-versions/{version}/text")
def get_text(
    version: UUID, listener: Listener, part: Annotated[int, Query(ge=1, le=100_000)] = 1
) -> dict[str, Any]:
    """One page of the text that was read. A file without pages comes in parts."""
    try:
        with engine().connect() as connection:
            found = library.text_of(connection, version, part, listener)
    except NotFoundError:
        raise NOT_FOUND from None
    return _with_original(found, listener)
