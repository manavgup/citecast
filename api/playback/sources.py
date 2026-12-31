"""The passages behind the sentences of an episode that was made from documents."""

from collections.abc import Iterable
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text


def quoted(connection: Connection, citations: Iterable[str]) -> dict[str, dict[str, Any]]:
    """By quote ID, in the form that the player already knows, with the range to mark."""
    rows = connection.execute(
        text("""
            select q.id::text as id, p.heading, p.text, p.page, d.name as source, null as url,
              json_build_array(q.first, q.past) as mark
            from quote q join passage p on p.id = q.passage_id
            join document_version v on v.id = p.document_version_id
            join document d on d.id = v.document_id where q.id = any(:ids)
        """),
        {"ids": [UUID(one) for one in set(citations)]},
    ).mappings()
    return {row["id"]: dict(row) | {"heading": row["heading"] or row["source"]} for row in rows}
