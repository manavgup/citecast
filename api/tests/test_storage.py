"""M2.7: files are stored once, never changed, and reached only by a short-lived address."""

import os
import re
import stat
import time
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine

from api import storage
from api.storage import ADDRESS_SECONDS, LocalStore
from api.tests.api_client import client

pytestmark = pytest.mark.proves("M2.7")

KEY = "k" * 32
AUDIO = bytes(range(256)) * 8


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[LocalStore]:
    monkeypatch.setenv("FILES_DIR", str(tmp_path))
    monkeypatch.setenv("FILE_SIGNING_KEY", KEY)
    storage.store.cache_clear()
    yield storage.store()
    storage.store.cache_clear()


def who(caller_id: str) -> UUID:
    return UUID(caller_id)


def test_the_same_bytes_are_stored_once(files: LocalStore, tmp_path: Path) -> None:
    ref = files.put(AUDIO, "m4a")
    assert files.put(AUDIO, "m4a") == ref
    assert files.put(AUDIO + b"!", "m4a") != ref
    assert files.read(ref) == AUDIO
    assert len([p for p in tmp_path.rglob("*") if p.is_file()]) == 2


@pytest.mark.parametrize("bad", ["../../etc/passwd", "x.json", "a" * 64, "a" * 64 + ".exe"])
def test_a_reference_cannot_reach_other_files(files: LocalStore, bad: str) -> None:
    with pytest.raises(FileNotFoundError):
        files.read(bad)
    with pytest.raises(FileNotFoundError):
        files.address(bad, uuid4())


def test_only_known_kinds_and_a_real_key(files: LocalStore, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="html"):
        files.put(b"<script>", "html")
    with pytest.raises(ValueError, match="32"):
        LocalStore(tmp_path, "short")


def test_an_address_works_for_its_listener_only(people: Engine, files: LocalStore) -> None:
    ana, ben = client("ana"), client("ben")
    ref = files.put(AUDIO, "m4a")
    address = files.address(ref, who(ana.get("/me").json()["id"]))
    good = ana.get(address)
    assert good.status_code == 200 and good.content == AUDIO
    assert good.headers["content-type"] == "audio/mp4"
    assert good.headers["x-content-type-options"] == "nosniff"
    assert good.headers["cache-control"].startswith("private")
    assert ben.get(address).status_code == 404
    assert client().get(address).status_code == 401


def test_an_expired_address_is_refused(
    people: Engine, files: LocalStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana = client("ana")
    address = files.address(files.put(AUDIO, "m4a"), who(ana.get("/me").json()["id"]))
    start = time.time()
    monkeypatch.setattr("api.storage.time.time", lambda: start + ADDRESS_SECONDS - 5)
    assert ana.get(address).status_code == 200
    monkeypatch.setattr("api.storage.time.time", lambda: start + ADDRESS_SECONDS + 1)
    refused = ana.get(address)
    assert refused.status_code == 403
    assert refused.json() == {"detail": {"code": "address_expired"}}
    later = re.sub(r"expires=(\d+)", lambda m: f"expires={int(m[1]) + 9999}", address)
    assert ana.get(later).status_code == 404


def test_a_changed_or_missing_file_is_not_found(people: Engine, files: LocalStore) -> None:
    ana = client("ana")
    listener = who(ana.get("/me").json()["id"])
    one, two = files.put(AUDIO, "m4a"), files.put(b"{}", "json")
    assert ana.get(files.address(one, listener).replace(one, two)).status_code == 404
    gone = files.address(one, listener)
    files.path(one).unlink()
    assert ana.get(gone).status_code == 404


def test_part_of_a_file_can_be_asked_for(people: Engine, files: LocalStore) -> None:
    """Without this, seeking restarts the audio from the beginning."""
    ana = client("ana")
    address = files.address(files.put(AUDIO, "m4a"), who(ana.get("/me").json()["id"]))
    part = ana.get(address, headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == AUDIO[100:200]
    assert ana.head(address).headers["accept-ranges"] == "bytes"


def test_a_failed_write_leaves_nothing_behind(
    files: LocalStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: object) -> None:
        raise OSError("The disk is full")

    with monkeypatch.context() as patch:
        patch.setattr("api.storage.os.replace", full)
        with pytest.raises(OSError, match="full"):
            files.put(AUDIO, "m4a")
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []
    assert files.read(files.put(AUDIO, "m4a")) == AUDIO


def test_a_file_is_saved_before_its_name_appears(
    files: LocalStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps: list[str] = []
    fsync, replace = os.fsync, os.replace

    def watch_fsync(handle: int) -> None:
        steps.append("folder" if stat.S_ISDIR(os.fstat(handle).st_mode) else "file")
        fsync(handle)

    def watch_replace(old: str, new: Path) -> None:
        steps.append("name")
        replace(old, new)

    monkeypatch.setattr("api.storage.os.fsync", watch_fsync)
    monkeypatch.setattr("api.storage.os.replace", watch_replace)
    ref = files.put(AUDIO, "m4a")
    assert steps == ["folder", "file", "name", "folder"]
    assert stat.S_IMODE(files.path(ref).stat().st_mode) == 0o400


def test_a_browser_keeps_a_file_only_while_its_address_works(
    people: Engine, files: LocalStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana = client("ana")
    address = files.address(files.put(AUDIO, "m4a"), who(ana.get("/me").json()["id"]))
    expires = int(re.findall(r"expires=(\d+)", address)[0])
    monkeypatch.setattr("api.storage.time.time", lambda: expires - 10)
    headers = ana.get(address).headers
    assert headers["cache-control"] == "private, max-age=10"
    assert "Cookie" in headers["vary"]
