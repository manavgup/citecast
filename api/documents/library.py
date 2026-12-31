"""Collections, documents and their versions. Everything here is private to its owner (ES-04)."""

from itertools import groupby
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from api.documents.passages import usable_words
from api.documents.reader import VERSION, Kind, Read
from api.playback.branches import NotFoundError
from api.storage import FileStore, ref_of
from workers.queue import add_job

FIRST_COLLECTION = "My documents"
# A document version can be used once it was read, and its owner knows what is missing.
USABLE = "(v.state = 'ready' or v.state = 'part_read' and v.confirmed_at is not null)"


class NothingToConfirmError(Exception):
    pass


def collections(connection: Connection, owner: UUID) -> list[dict[str, Any]]:
    """The first visit makes one."""
    who = {"owner": owner}
    # So that two first visits at once make only one.
    connection.execute(text("select 1 from listener where id = :owner for update"), who)
    query = text("select id, name from collection where owner_id = :owner order by created_at, id")
    if not connection.execute(query, who).first():
        connection.execute(
            text("insert into collection (id, owner_id, name) values (:id, :owner, :name)"),
            who | {"id": uuid4(), "name": FIRST_COLLECTION},
        )
    return [dict(row) for row in connection.execute(query, who).mappings()]


def _own(connection: Connection, table: str, key: UUID, owner: UUID) -> Any:
    query = f"select * from {table} where id = :id and owner_id = :owner"  # noqa: S608 - our names
    row = connection.execute(text(query), {"id": key, "owner": owner}).one_or_none()
    if row is None:
        raise NotFoundError
    return row


def own_version(connection: Connection, version: UUID, owner: UUID) -> Any:
    query = """
        select v.*, d.name from document_version v join document d on d.id = v.document_id
        where v.id = :id and d.owner_id = :owner
    """
    row = connection.execute(text(query), {"id": version, "owner": owner}).one_or_none()
    if row is None:
        raise NotFoundError
    return row


# Words that look like an instruction to an AI. Only for a note: nothing depends on it, and a
# security policy may quote such words (ES-05 section 7).
TOLD_AI = (
    r"\m(ignore|disregard|forget|override|bypass)\M[^.!?]{0,40}"
    r"\m(instructions?|rules|prompts?|guidelines|guardrails)\M"
    r"|\m(notes?|messages?|attention)\M:? (to|for) (the |an? |any |all )?"
    r"(ai|ais|llm|chatbot|assistant|language model)\M"
    r"|\msystem prompt\M|\myou are (now )?(an? )?(ai|chatbot|language model)\M"
)


def own_collection(connection: Connection, collection: UUID, owner: UUID) -> dict[str, Any]:
    """A collection with its documents, each with the newest version that can be used.

    `newer` is a version after that one, which is still read, not confirmed or not added. If no
    version can be used, the newest one is shown.
    """
    row = _own(connection, "collection", collection, owner)
    _give_up_stuck(connection, collection)
    versions = connection.execute(
        text(f"""
            select d.id, d.name, d.created_at, v.id as version_id, v.number,
              v.kind, v.state, v.problem, v.missing, v.pages, v.words, v.usable_words,
              v.confirmed_at is not null as confirmed, {USABLE} as usable,
              (select jsonb_build_object('page', p.page) from passage p
               where p.document_version_id = v.id and p.left_out is null and p.text ~* :told_ai
               order by p.position limit 1) as told_ai
            from collection_document c join document d on d.id = c.document_id
            join document_version v on v.document_id = d.id
            where c.collection_id = :id order by d.created_at, d.id, v.number desc
        """),  # noqa: S608 - a fixed condition
        {"id": collection, "told_ai": TOLD_AI},
    ).mappings()
    documents: list[dict[str, Any]] = []
    for _, group in groupby(versions, key=lambda one: one["id"]):
        every = [dict(one) for one in group]
        shown = next((one for one in every if one["usable"]), every[0])
        documents.append(shown | {"newer": None if shown is every[0] else every[0]})
    return {"id": row.id, "name": row.name, "documents": documents}


def _give_up_stuck(connection: Connection, collection: UUID) -> None:
    """A file whose job used up its tries would otherwise say "Reading" for ever."""
    connection.execute(
        text("""
            update document_version v set state = 'not_added', problem = 'took_too_long'
            from collection_document c
            where c.collection_id = :id and v.document_id = c.document_id and v.state = 'reading'
              and exists (select 1 from job where key like 'read:' || v.id || '%')
              and not exists (select 1 from job where key like 'read:' || v.id || '%'
                              and state <> 'failed')
        """),
        {"id": collection},
    )


def own_document(connection: Connection, document: UUID, owner: UUID) -> None:
    _own(connection, "document", document, owner)


# Its owner, and whoever may open an episode that uses it, before or after publication (DOC-009).
MAY_READ = """
    (d.owner_id = :person or exists (
       select 1 from episode_document u join episode_version o on o.id = u.episode_version_id
       join episode e on e.id = o.episode_id
       where u.document_version_id = v.id and (may_hear(o.id, :person)
         or e.withdrawn_at is null and exists (
           select 1 from episode_person p where p.episode_id = e.id
             and p.listener_id = :person and p.role = 'reviewer'))))
"""
PASSAGES_IN_A_PART = 10  # of a file without pages


def quoted(connection: Connection, quote: UUID, person: UUID) -> dict[str, Any]:
    """The page that a quote is on, with the range to mark (DOC-011)."""
    query = f"""
        select q.passage_id, q.first, q.past, p.document_version_id, p.page, p.position
        from quote q join passage p on p.id = q.passage_id
        join document_version v on v.id = p.document_version_id
        join document d on d.id = v.document_id where q.id = :id and {MAY_READ}
    """  # noqa: S608 - a fixed condition
    row = connection.execute(text(query), {"id": quote, "person": person}).one_or_none()
    if row is None:
        raise NotFoundError
    part = row.page or row.position // PASSAGES_IN_A_PART + 1
    return text_of(connection, row.document_version_id, part, person) | {
        "passage_id": row.passage_id,
        "mark": [row.first, row.past],
    }


def text_of(connection: Connection, version: UUID, part: int, person: UUID) -> dict[str, Any]:
    """One page of a document version. A file without pages is shown in parts."""
    query = f"""
        select v.id, v.number, v.kind, v.file_ref, v.created_at, d.name,
          (select max(page) from passage where document_version_id = v.id) as last_page,
          (select max(position) from passage where document_version_id = v.id) as last,
          v.pages
        from document_version v join document d on d.id = v.document_id
        where v.id = :id and {MAY_READ}
    """  # noqa: S608 - a fixed condition
    row = connection.execute(text(query), {"id": version, "person": person}).one_or_none()
    if row is None:
        raise NotFoundError
    where = "page = :part" if row.last_page else "position / :size = :part - 1"
    passages = connection.execute(
        text(f"""
            select id, heading, kind, text, left_out from passage
            where document_version_id = :version and {where} order by position
        """),  # noqa: S608 - one of two fixed conditions
        {"version": version, "part": part, "size": PASSAGES_IN_A_PART},
    ).mappings()
    return {
        "document": row.name,
        "document_version_id": row.id,
        "kind": row.kind,
        "version": row.number,
        "added": row.created_at,
        "page": part if row.last_page else None,
        "part": part,
        "parts": max(row.pages or 0, row.last_page)
        if row.last_page
        else (row.last or 0) // PASSAGES_IN_A_PART + 1,
        "passages": [dict(one) for one in passages],
        "file_ref": row.file_ref,
    }


def usable_versions(connection: Connection, collection: UUID, owner: UUID) -> list[UUID]:
    """The newest version that can be used, of each document in the collection."""
    _own(connection, "collection", collection, owner)
    query = f"""
        select distinct on (v.document_id) v.id
        from collection_document c join document_version v on v.document_id = c.document_id
        where c.collection_id = :id and {USABLE} order by v.document_id, v.number desc
    """  # noqa: S608 - a fixed condition
    return list(connection.execute(text(query), {"id": collection}).scalars())


def add_document(
    connection: Connection,
    store: FileStore,
    owner: UUID,
    collection: UUID,
    name: str,
    kind: Kind,
    data: bytes,
) -> Any:
    """Stores a file and queues its reading. The same bytes again are the same document."""
    _own(connection, "collection", collection, owner)
    ref = _lock_file(connection, data, kind)
    query = """
        select v.* from document_version v join document d on d.id = v.document_id
        where d.owner_id = :owner and v.file_ref = :ref order by v.created_at limit 1
    """
    row = connection.execute(text(query), {"owner": owner, "ref": ref}).one_or_none()
    if row is None:
        document = uuid4()
        connection.execute(
            text("insert into document (id, owner_id, name) values (:id, :owner, :name)"),
            {"id": document, "owner": owner, "name": name},
        )
        row = _new_version(connection, store, document, kind, data)
    elif row.state == "not_added":
        # Nothing was made from it, so it may be read again.
        query = "update document_version set state = 'reading', problem = null where id = :id"
        connection.execute(text(query), {"id": row.id})
        _queue(connection, row.id, again=True)
    connection.execute(
        text("""
            insert into collection_document (collection_id, document_id)
            values (:collection, :document) on conflict do nothing
        """),
        {"collection": collection, "document": row.document_id},
    )
    return own_version(connection, row.id, owner)


def add_version(
    connection: Connection,
    store: FileStore,
    owner: UUID,
    document: UUID,
    name: str,
    kind: Kind,
    data: bytes,
) -> Any:
    """A newer file for the same document. What was made from the older one stays as it is.

    The document keeps its name, unless nothing of it could be read before.
    """
    _own(connection, "document", document, owner)
    ref = _lock_file(connection, data, kind)
    connection.execute(text("select 1 from document where id = :id for update"), {"id": document})
    query = """
        update document set name = :name where id = :id and not exists (
          select 1 from document_version where document_id = :id and state <> 'not_added')
    """
    connection.execute(text(query), {"id": document, "name": name})
    query = "select id from document_version where document_id = :id and file_ref = :ref"
    same = connection.execute(text(query), {"id": document, "ref": ref}).scalar_one_or_none()
    made = same or _new_version(connection, store, document, kind, data).id
    return own_version(connection, made, owner)


def _lock_file(connection: Connection, data: bytes, kind: Kind) -> str:
    """So that nobody deletes a file while someone else adds the same one."""
    ref = ref_of(data, kind)
    connection.execute(text("select pg_advisory_xact_lock(hashtext(:ref))"), {"ref": ref})
    return ref


def _new_version(
    connection: Connection, store: FileStore, document: UUID, kind: Kind, data: bytes
) -> Any:
    row = connection.execute(
        text("""
            insert into document_version (id, document_id, number, kind, file_ref, state)
            select :id, :document, coalesce(max(number), 0) + 1, :kind, :ref, 'reading'
            from document_version where document_id = :document returning *
        """),
        {"id": uuid4(), "document": document, "kind": kind, "ref": store.put(data, kind)},
    ).one()
    _queue(connection, row.id)
    return row


def _queue(connection: Connection, version: UUID, *, again: bool = False) -> None:
    key = f"read:{version}" + (f":{uuid4()}" if again else "")
    add_job(connection, "background", "read_document", {"version_id": str(version)}, key=key)


def save_read(connection: Connection, version: UUID, found: Read) -> bool:
    """False if the document was deleted meanwhile, or was read already."""
    done = connection.execute(
        text("""
            update document_version set state = :state, problem = :problem,
              missing = cast(:missing as jsonb), pages = :pages, words = :words,
              usable_words = :usable, read_by = :read_by
            where id = :id and state = 'reading'
        """),
        {
            "id": version,
            "state": found.state,
            "problem": found.problem,
            "missing": found.missing_json(),
            "pages": found.pages,
            "words": sum(len(one.text.split()) for one in found.passages),
            "usable": usable_words(found.passages),
            "read_by": VERSION,
        },
    )
    if done.rowcount and found.passages:
        connection.execute(
            text("""
                insert into passage (id, document_version_id, position, page, heading, kind, text,
                  left_out, words)
                values (:id, :version, :position, :page, :heading, :kind, :text, :left_out, :words)
            """),
            [
                {
                    "id": uuid4(),
                    "version": version,
                    "position": position,
                    "page": one.page,
                    "heading": one.heading,
                    "kind": one.kind,
                    "text": one.text,
                    "left_out": one.left_out,
                    "words": len(one.text.split()),
                }
                for position, one in enumerate(found.passages)
            ],
        )
    return done.rowcount == 1


def confirm(connection: Connection, version: UUID, owner: UUID) -> None:
    """The owner knows which pages are missing and uses the document without them."""
    own_version(connection, version, owner)
    done = connection.execute(
        text("""
            update document_version set confirmed_by = :owner,
              confirmed_at = coalesce(confirmed_at, now())
            where id = :id and state = 'part_read'
        """),
        {"id": version, "owner": owner},
    )
    if not done.rowcount:
        raise NothingToConfirmError


def delete(connection: Connection, document: UUID, owner: UUID) -> list[str]:
    """Removes a document, its text and its claims. Its files are for remove_file, afterwards."""
    _own(connection, "document", document, owner)
    key = {"id": document}
    query = "select distinct file_ref from document_version where document_id = :id"
    refs = list(connection.execute(text(query), key).scalars())
    connection.execute(text("delete from document where id = :id"), key)
    return refs


def remove_file(connection: Connection, store: FileStore, ref: str) -> None:
    """In a transaction of its own, so a delete that was not saved never loses a file."""
    connection.execute(text("select pg_advisory_xact_lock(hashtext(:ref))"), {"ref": ref})
    used = text("select 1 from document_version where file_ref = :ref limit 1")
    if not connection.execute(used, {"ref": ref}).first():
        store.delete(ref)
