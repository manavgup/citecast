"""The API."""

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from api import storage
from api.access import sign_in
from api.database import engine
from api.documents import routes as documents
from api.playback import routes
from api.review import routes as review
from api.writing import routes as writing

app = FastAPI(title="Citecast")
app.add_middleware(sign_in.SignInRequired)
app.include_router(sign_in.router)
app.include_router(storage.router)
app.include_router(routes.router)
app.include_router(documents.router)
app.include_router(writing.router)
app.include_router(review.router)


@app.exception_handler(RequestValidationError)
def bad_request(_: Request, error: RequestValidationError) -> JSONResponse:
    """Names the fields that are wrong. The usual answer repeats what was sent, even a password."""
    fields = [".".join(str(part) for part in problem["loc"]) for problem in error.errors()]
    return JSONResponse({"detail": {"code": "bad_request", "fields": fields}}, 422)


@app.get("/health")
def health() -> dict[str, str]:
    """The process is running."""
    return {"status": "ok"}


@app.get("/ready")
def ready() -> dict[str, str]:
    """The process can also reach its database."""
    try:
        with engine().connect() as connection:
            connection.execute(text("select 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "The database is not available.") from None
    return {"status": "ok"}
