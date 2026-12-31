"""The API. Only its health checks exist so far."""

from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from api.database import engine

app = FastAPI(title="Citecast")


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
