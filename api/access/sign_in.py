"""Who is calling. Every request needs a signed-in listener unless PUBLIC names it."""

import hashlib
import os
import secrets
from functools import cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocket

from api.access.passwords import hash_password, matches
from api.database import engine

COOKIE = "citecast_session"
HOURS = 12
PUBLIC = {("GET", "/health"), ("GET", "/ready"), ("POST", "/sessions")}

router = APIRouter()


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


@cache
def _unknown_person() -> str:
    """Checked when the name is wrong, so a wrong name takes as long as a wrong password."""
    return hash_password(secrets.token_urlsafe())


def _cookie_is_secure() -> bool:
    """Off only for plain HTTP on a local machine."""
    return os.environ.get("ALLOW_INSECURE_COOKIE") != "true"


def find_listener(token: str | None) -> UUID | None:
    if not token:
        return None
    query = "select listener_id from session where token_hash = :hash and expires_at > now()"
    with engine().connect() as connection:
        return connection.execute(text(query), {"hash": _hash(token)}).scalar_one_or_none()


class SignInRequired:
    """Wraps the whole API, so pages, folders and unknown addresses are closed too."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._app(scope, receive, send)
            return
        if (scope.get("method"), scope["path"]) not in PUBLIC:
            token = HTTPConnection(scope).cookies.get(COOKIE)
            listener = await run_in_threadpool(find_listener, token)
            if listener is None:
                if scope["type"] == "websocket":
                    await WebSocket(scope, receive, send).close(1008)
                    return
                refused = JSONResponse({"detail": {"code": "signed_out"}}, 401)
                await refused(scope, receive, send)
                return
            scope.setdefault("state", {})["listener"] = listener
        await self._app(scope, receive, send)


def _listener(request: Request) -> UUID:
    return request.state.listener


Listener = Annotated[UUID, Depends(_listener)]


class SignIn(BaseModel):
    name: str = Field(max_length=200)
    password: str = Field(max_length=1000)


@router.post("/sessions", status_code=204)
def sign_in(body: SignIn, response: Response) -> None:
    with engine().begin() as connection:
        row = connection.execute(
            text("select id, password_hash from listener where name = :name"), {"name": body.name}
        ).one_or_none()
        if not matches(body.password, row.password_hash if row else _unknown_person()) or not row:
            raise HTTPException(401, {"code": "wrong_name_or_password"})
        token = secrets.token_urlsafe(32)
        connection.execute(text("delete from session where expires_at <= now()"))
        connection.execute(
            text(
                "insert into session (token_hash, listener_id, expires_at)"
                " values (:hash, :listener, now() + make_interval(hours => :hours))"
            ),
            {"hash": _hash(token), "listener": row.id, "hours": HOURS},
        )
    response.set_cookie(
        COOKIE,
        token,
        max_age=HOURS * 3600,
        httponly=True,
        secure=_cookie_is_secure(),
        samesite="strict",
    )


@router.delete("/sessions", status_code=204)
def sign_out(request: Request, response: Response) -> None:
    with engine().begin() as connection:
        connection.execute(
            text("delete from session where token_hash = :hash"),
            {"hash": _hash(request.cookies[COOKIE])},
        )
    response.delete_cookie(COOKIE, httponly=True, secure=_cookie_is_secure(), samesite="strict")


@router.get("/me")
def me(listener: Listener) -> dict[str, str]:
    with engine().connect() as connection:
        name = connection.execute(
            text("select name from listener where id = :id"), {"id": listener}
        ).scalar_one()
    return {"id": str(listener), "name": name}
