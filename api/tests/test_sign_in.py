"""M2.8: a signed-out request to any endpoint is refused."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from starlette.applications import Starlette
from starlette.routing import Mount, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from api.access import test_users
from api.access.sign_in import COOKIE, PUBLIC, SignInRequired
from api.main import app
from api.tests.api_client import PASSWORD, client

pytestmark = pytest.mark.proves("M2.8")


def test_every_endpoint_is_closed_to_a_signed_out_request(people: Engine) -> None:
    caller = client()
    listed = [
        (method.upper(), re.sub(r"\{\w+\}", "x", path))
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    ]
    assert ("GET", "/files/x") in listed and ("GET", "/me") in listed
    others = [("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/no-such-page"), ("PUT", "/me")]
    others += [("GET", "/health/"), ("GET", "//health"), ("GET", "/sessions"), ("HEAD", "/me")]
    for method, path in listed + others:
        if (method, path) in PUBLIC:
            continue
        for cookies in ({}, {COOKIE: "made-up"}):
            caller.cookies.clear()
            caller.cookies.update(cookies)
            assert caller.request(method, path).status_code == 401, f"{method} {path}"


def test_folders_and_sockets_are_closed_too(people: Engine, tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("secret")

    async def socket(connection: WebSocket) -> None:
        await connection.accept()

    inner = Starlette(
        routes=[Mount("/folder", StaticFiles(directory=tmp_path)), WebSocketRoute("/live", socket)]
    )
    caller = TestClient(SignInRequired(inner))
    assert caller.get("/folder/secret.txt").status_code == 401
    with pytest.raises(WebSocketDisconnect), caller.websocket_connect("/live"):
        pass


def test_only_these_are_public() -> None:
    assert {("GET", "/health"), ("GET", "/ready"), ("POST", "/sessions")} == PUBLIC


def test_signing_in_and_out(people: Engine) -> None:
    ana, ben = client("ana"), client("ben")
    assert ana.get("/me").json()["name"] == "ana"
    assert ben.get("/me").json()["name"] == "ben"
    token = ana.cookies[COOKIE]
    assert ana.delete("/sessions").status_code == 204
    assert COOKIE not in ana.cookies
    ana.cookies.set(COOKIE, token)
    assert ana.get("/me").status_code == 401
    assert ben.get("/me").status_code == 200


@pytest.mark.parametrize(
    ("name", "password"), [("ana", "wrong"), ("nobody", PASSWORD), ("ana", ""), ("ANA", PASSWORD)]
)
def test_wrong_details_say_the_same_thing(people: Engine, name: str, password: str) -> None:
    response = client().post("/sessions", json={"name": name, "password": password})
    assert response.status_code == 401
    assert response.json() == {"detail": {"code": "wrong_name_or_password"}}
    assert "set-cookie" not in response.headers


def test_a_session_ends(people: Engine) -> None:
    ana = client("ana")
    with people.begin() as owner:
        owner.execute(text("update session set expires_at = now()"))
    assert ana.get("/me").status_code == 401
    client("ben")
    with people.connect() as owner:
        assert owner.execute(text("select count(*) from session")).scalar() == 1


def test_the_cookie_is_protected(people: Engine) -> None:
    response = client().post("/sessions", json={"name": "ana", "password": PASSWORD})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie


def test_the_database_holds_no_password_or_token(people: Engine) -> None:
    token = client("ana").cookies[COOKIE]
    with people.connect() as owner:
        people_rows = str(owner.execute(text("select * from listener")).all())
        sessions = str(owner.execute(text("select * from session")).all())
    assert PASSWORD not in people_rows and token not in sessions


def test_test_users_need_a_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_USER_PASSWORD", raising=False)
    assert test_users.main() == 1
