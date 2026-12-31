"""Background work on documents: reading a file, and numbers for search by meaning."""

from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from api.database import engine
from api.documents import library, search
from api.documents.reader import read
from api.models.settings import embedding_model
from api.storage import store
from workers.queue import Commit


def read_document(payload: dict[str, Any]) -> Commit:
    version = UUID(payload["version_id"])
    with engine().connect() as connection:
        query = "select kind, file_ref from document_version where id = :id and state = 'reading'"
        row = connection.execute(text(query), {"id": version}).one_or_none()
    if row is None:
        return lambda _: None
    found = read(row.kind, store().read(row.file_ref))

    def commit(connection: Connection) -> None:
        if library.save_read(connection, version, found):
            search.queue_embeddings(connection, version)

    return commit


def embed_passages(payload: dict[str, Any]) -> Commit:
    key = {"id": UUID(payload["version_id"]), "first": payload["first"], "size": search.BATCH}
    with engine().connect() as connection:
        rows = connection.execute(
            text("""
                select id, heading, text from passage where document_version_id = :id
                  and position >= :first and position < :first + :size and left_out is null
            """),
            key,
        ).all()
    if not rows:
        return lambda _: None
    model = embedding_model()
    texts = [f"{row.heading}\n{row.text}" if row.heading else row.text for row in rows]
    numbers = model.embed(texts, 600)

    def commit(connection: Connection) -> None:
        connection.execute(
            text("update passage set embedding = :numbers, embedded_by = :model where id = :id"),
            [
                {"id": row.id, "numbers": one, "model": search.model_name(model)}
                for row, one in zip(rows, numbers, strict=True)
            ],
        )

    return commit
