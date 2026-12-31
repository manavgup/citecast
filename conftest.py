"""Test set-up: what each test proves, for tools/proof.py, and a real PostgreSQL database."""

import os
from collections.abc import Iterator
from functools import cache
from hashlib import sha256
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, text

from api import database, storage
from api.access import test_users
from api.models import settings as models
from api.speech import audio
from api.speech import settings as speech
from api.tests import listening, making
from api.tests.api_client import PASSWORD, client


def pytest_configure(config: pytest.Config) -> None:
    os.environ["ALLOW_TEST_MODEL"] = "yes"
    config.addinivalue_line("markers", "proves(*names): the spec tests or tasks this test proves")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        for mark in item.iter_markers("proves"):
            item.user_properties += [("proves", name) for name in mark.args]


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        if os.environ.get("CI") == "true":
            pytest.fail("DATABASE_URL is missing, so the database was not tested.")
        pytest.skip("Set DATABASE_URL to test the database.")
    assert "localhost" in url or "127.0.0.1" in url, "These tests empty the database."
    return url


@pytest.fixture
def engine(database_url: str) -> Iterator[Engine]:
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Connection]:
    """A connection with the application's own rights, not the owner's."""
    with engine.connect() as connection:
        connection.execute(text("set role citecast_app"))
        yield connection
        connection.rollback()


@pytest.fixture
def people(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """The test users ana and ben, in the database that the API itself uses."""
    monkeypatch.setenv("TEST_USER_PASSWORD", PASSWORD)
    database.engine.cache_clear()
    assert test_users.main() == 0
    yield engine
    database.engine().dispose()
    database.engine.cache_clear()
    with engine.begin() as owner:
        owner.execute(text("truncate listener cascade"))


# Encoding is slow, and the test tones are the same in every test.
_finish, _encode = cache(audio.finish), cache(audio.for_player)


@pytest.fixture
def studio(people: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """The API's own database and an empty file store, with test tones in place of voices."""
    monkeypatch.setattr(audio, "finish", _finish)
    monkeypatch.setattr(audio, "for_player", _encode)
    monkeypatch.setenv("SPEECH_PROVIDER", "fake")
    monkeypatch.setenv("FILES_DIR", str(tmp_path))
    monkeypatch.setenv("FILE_SIGNING_KEY", "k" * 32)
    for cached in (storage.store, speech.settings, speech.provider):
        cached.cache_clear()
    listening.empty(people)
    yield people
    listening.empty(people)
    for cached in (storage.store, speech.settings, speech.provider):
        cached.cache_clear()


@pytest.fixture
def player(studio: Engine) -> listening.Player:
    """Ana, with her own copy of the first sample episode."""
    return listening.Player(client("ana"), studio, listening.publish(studio)).open()


@pytest.fixture
def maker(studio: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[making.Maker]:
    """Ana in Studio, with canned replies in place of a model.

    Levelling and encoding are left out, because they take most of the time and have their own
    tests. test_whole_way.py keeps them.
    """
    monkeypatch.setenv("MODEL_PROVIDER", "fake")
    monkeypatch.setattr(audio, "finish", audio.Finished)
    monkeypatch.setattr(audio, "for_player", lambda sound: b"not encoded" + sha256(sound).digest())  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    models.model.cache_clear()
    yield making.Maker(client("ana"), studio)
    models.model.cache_clear()
