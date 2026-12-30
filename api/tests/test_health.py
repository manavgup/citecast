import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from api.database import engine
from api.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_engine() -> Iterator[None]:
    engine.cache_clear()
    yield
    if engine.cache_info().currsize:
        engine().dispose()
    engine.cache_clear()


def test_health_reports_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="Set DATABASE_URL to test this.")
def test_ready_when_the_database_answers() -> None:
    assert client.get("/ready").status_code == 200


def test_not_ready_without_a_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://nobody:secret@127.0.0.1:1/none")
    response = client.get("/ready")
    assert response.status_code == 503
    assert "secret" not in response.text
