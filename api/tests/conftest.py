"""A real PostgreSQL database for tests. Every test's changes are rolled back."""

import os
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, text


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
