"""Files for audio and timings, behind an interface.

A file is named after its content, so finished audio cannot change and equal files are stored
once. A player gets a short-lived address that works only for the listener it was made for.
"""

import hashlib
import hmac
import os
import re
import tempfile
import time
from functools import cache
from pathlib import Path
from typing import Annotated, Protocol
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from api.access.sign_in import Listener

OFFICE = "application/vnd.openxmlformats-officedocument"
TYPES = {
    "wav": "audio/wav",
    "m4a": "audio/mp4",
    "json": "application/json",
    # Documents that people add (ES-04). Only a PDF opens in the browser.
    "pdf": "application/pdf",
    "docx": f"{OFFICE}.wordprocessingml.document",
    "pptx": f"{OFFICE}.presentationml.presentation",
    "md": "text/markdown",
    "txt": "text/plain",
}
DOWNLOADED = {"docx", "pptx", "md", "txt"}
REF = re.compile(rf"[0-9a-f]{{64}}\.(?:{'|'.join(TYPES)})")
ADDRESS_SECONDS = 15 * 60
# A process that stops while writing leaves a file with this name. The clean-up of unused files
# (ES-02 section 9) must remove these too.
PARTIAL = "partial-"


def ref_of(data: bytes, kind: str) -> str:
    """The name that this content has, stored or not."""
    return f"{hashlib.sha256(data).hexdigest()}.{kind}"


def _save_folder(folder: Path) -> None:
    """Without this, a power cut could lose the name of a file that is already saved."""
    handle = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


class FileStore(Protocol):
    def put(self, data: bytes, kind: str) -> str:
        """Stores a file and returns its reference. Storing the same bytes again does nothing."""
        ...

    def read(self, ref: str) -> bytes: ...

    def delete(self, ref: str) -> None:
        """For documents only. The caller makes sure that nothing else uses the file."""
        ...

    def address(self, ref: str, listener: UUID) -> str:
        """A web address that works for this listener for a short time."""
        ...


class LocalStore:
    """Files in a folder, served by the API. For one machine."""

    def __init__(self, folder: Path, key: str) -> None:
        if len(key) < 32:
            raise ValueError("FILE_SIGNING_KEY needs at least 32 characters.")
        self._folder = folder.resolve()
        self._key = key.encode()

    def path(self, ref: str) -> Path:
        if not REF.fullmatch(ref):
            raise FileNotFoundError(ref)
        # The name is already checked. This also holds if that check is ever loosened.
        full = os.path.normpath(os.path.join(self._folder, ref[:2], ref))
        if not full.startswith(f"{self._folder}{os.sep}"):
            raise FileNotFoundError(ref)
        return Path(full)

    def put(self, data: bytes, kind: str) -> str:
        if kind not in TYPES:
            raise ValueError(f"Cannot store {kind} files.")
        ref = ref_of(data, kind)
        target = self.path(ref)
        if target.exists():
            return ref
        target.parent.mkdir(parents=True, exist_ok=True)
        _save_folder(self._folder)
        # Written beside its final place and then renamed, so nobody can read half a file.
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=PARTIAL, delete=False) as file:
            try:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
                os.chmod(file.name, 0o400)
                os.replace(file.name, target)
            except BaseException:
                Path(file.name).unlink(missing_ok=True)
                raise
        _save_folder(target.parent)
        return ref

    def read(self, ref: str) -> bytes:
        return self.path(ref).read_bytes()

    def delete(self, ref: str) -> None:
        self.path(ref).unlink(missing_ok=True)

    def _sign(self, ref: str, listener: UUID, expires: int) -> str:
        message = f"{ref}\n{listener}\n{expires}".encode()
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()

    def address(self, ref: str, listener: UUID) -> str:
        self.path(ref)
        expires = int(time.time()) + ADDRESS_SECONDS
        return f"/files/{ref}?expires={expires}&signature={self._sign(ref, listener, expires)}"

    def check(self, ref: str, listener: UUID, expires: int, signature: str) -> None:
        if not hmac.compare_digest(self._sign(ref, listener, expires), signature):
            raise PermissionError("not_found")
        if expires <= time.time():
            raise PermissionError("address_expired")


@cache
def store() -> LocalStore:
    return LocalStore(Path(os.environ["FILES_DIR"]), os.environ["FILE_SIGNING_KEY"])


router = APIRouter()


@router.head("/files/{ref}", operation_id="check_file")
@router.get("/files/{ref}", operation_id="get_file")
def get_file(
    ref: str,
    expires: int,
    signature: Annotated[str, Query(pattern="^[0-9a-f]{64}$")],
    listener: Listener,
) -> FileResponse:
    """Answers range requests too. Without them, seeking restarts a file from its beginning."""
    try:
        store().check(ref, listener, expires, signature)
        path = store().path(ref)
        if not path.is_file():
            raise FileNotFoundError(ref)
    except PermissionError as refused:
        code = str(refused)
        raise HTTPException(403 if code == "address_expired" else 404, {"code": code}) from None
    except FileNotFoundError:
        raise HTTPException(404, {"code": "not_found"}) from None
    kind = ref.rsplit(".", 1)[1]
    return FileResponse(
        path,
        media_type=TYPES[kind],
        filename=f"document.{kind}" if kind in DOWNLOADED else None,
        headers={
            # A browser may keep it only for as long as the address works, and for this person.
            "Cache-Control": f"private, max-age={max(0, expires - int(time.time()))}",
            "Vary": "Cookie",
            "X-Content-Type-Options": "nosniff",
        },
    )
