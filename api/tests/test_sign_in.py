"""M2.8: a signed-out request to any endpoint is refused."""

import asyncio
import json
import re
import threading
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from starlette.applications import Starlette
from starlette.routing import Mount, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.types import Message
from starlette.websockets import WebSocket, WebSocketDisconnect

from api.access import sign_in, test_users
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
    others += [("GET", "/health/"), ("GET", "/sessions"), ("HEAD", "/me")]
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


def test_a_doubled_slash_is_not_the_public_page(people: Engine) -> None:
    """Sent directly, because the test client tidies such an address before sending it."""
    sent: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": "//health",
        "headers": [],
        "query_string": b"",
    }
    asyncio.run(SignInRequired(app)(scope, receive, send))
    assert sent[0]["status"] == 401


def test_the_test_users_never_replace_a_real_person(
    people: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with people.begin() as owner:
        owner.execute(text("delete from listener"))
        owner.execute(text("insert into listener values (:id, 'ben', 'kept')"), {"id": uuid4()})
    monkeypatch.setenv("TEST_USER_PASSWORD", PASSWORD)
    assert test_users.main() == 1
    with people.connect() as owner:
        assert owner.execute(text("select name, password_hash from listener")).all() == [
            ("ben", "kept")
        ]


def test_a_new_password_ends_old_sessions(people: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    ana = client("ana")
    assert test_users.main() == 0
    assert ana.get("/me").status_code == 200
    monkeypatch.setenv("TEST_USER_PASSWORD", "another")
    assert test_users.main() == 0
    assert ana.get("/me").status_code == 401


@pytest.mark.parametrize("bad", ["a\0b", "\ud800"])
def test_text_that_cannot_be_stored_is_simply_wrong(people: Engine, bad: str) -> None:
    for body in ({"name": bad, "password": PASSWORD}, {"name": "ana", "password": bad}):
        response = client().post(
            "/sessions", content=json.dumps(body), headers={"Content-Type": "application/json"}
        )
        assert response.status_code in (401, 422)


def test_an_unknown_name_takes_as_long_as_a_wrong_password(
    people: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked: list[str] = []

    def count(password: str, stored: str) -> bool:
        checked.append(stored)
        return False

    monkeypatch.setattr(sign_in, "matches", count)
    for name in ("ana", "nobody"):
        client().post("/sessions", json={"name": name, "password": "x"})
    assert len(checked) == 2


def test_a_flood_of_sign_ins_is_turned_away(
    people: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana = client("ana")
    full = threading.BoundedSemaphore(1)
    full.acquire()
    monkeypatch.setattr(sign_in, "_checks", full)
    refused = client().post("/sessions", json={"name": "ben", "password": PASSWORD})
    assert refused.status_code == 429
    assert ana.get("/me").status_code == 200


def test_a_session_lasts_twelve_hours(people: Engine) -> None:
    client("ana")
    query = "select extract(epoch from expires_at - now()) / 3600 from session"
    with people.connect() as owner:
        assert 11.9 < float(owner.execute(text(query)).scalar_one()) <= 12
