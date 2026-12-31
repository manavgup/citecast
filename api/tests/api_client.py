"""A signed-in or signed-out caller for API tests."""

from fastapi.testclient import TestClient

from api.main import app

PASSWORD = "correct horse"  # noqa: S105


def client(name: str | None = None) -> TestClient:
    # The session cookie is only sent over HTTPS.
    caller = TestClient(app, base_url="https://testserver")
    if name:
        response = caller.post("/sessions", json={"name": name, "password": PASSWORD})
        assert response.status_code == 204, response.text
    return caller
