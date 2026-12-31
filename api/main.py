"""The API."""

from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from api import storage
from api.access import sign_in
from api.database import engine

app = FastAPI(title="Citecast")
app.add_middleware(sign_in.SignInRequired)
app.include_router(sign_in.router)
app.include_router(storage.router)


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
