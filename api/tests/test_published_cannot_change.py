"""T-BRN-01: nothing the application does can change a published episode version."""

from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from api.tests import sample

pytestmark = pytest.mark.proves("T-BRN-01", "M2.6")


def refused(db: Connection, statement: str, **values: object) -> None:
    with pytest.raises(IntegrityError, match="cannot be changed"), db.begin_nested():
        db.execute(text(statement), values)


def columns(db: Connection, table: str) -> list[str]:
    query = "select column_name from information_schema.columns where table_name = :table"
    return list(db.execute(text(query), {"table": table}).scalars())


def test_every_update_and_delete_is_refused(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    protected = {
        "episode_version": ("id", rows.version),
        "chapter": ("episode_version_id", rows.version),
        "segment_version": ("id", rows.segment),
        "branch": ("id", rows.master),
        "playlist_item": ("id", rows.master_item),
    }
    for table, (key, value) in protected.items():
        names = columns(db, table)
        assert names
        for name in names:
            refused(db, f"update {table} set {name} = {name} where {key} = :id", id=value)
        refused(db, f"delete from {table} where {key} = :id", id=value)


def test_nothing_can_be_added_to_it(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    with pytest.raises(IntegrityError, match="cannot be changed"), db.begin_nested():
        sample.item(db, rows.master, rows.segment, order_key="z")
    with pytest.raises(IntegrityError, match="cannot be changed"), db.begin_nested():
        sample.insert(db, "chapter", episode_version_id=rows.version, number=2, title="Two")
    move = "update playlist_item set branch_id = :to, order_key = 'z' where id = :id"
    refused(db, move, to=rows.master, id=rows.copy_item)


def test_an_empty_episode_cannot_be_published(db: Connection) -> None:
    """It could never be repaired."""
    publish = "update episode_version set published_at = now() where id = :id"
    version = sample.insert(db, "episode_version", episode_id=uuid4(), number=1, title="T")
    for step in ("no master", "no items"):
        with pytest.raises(IntegrityError, match="needs a master playlist"), db.begin_nested():
            db.execute(text(publish), {"id": version})
        if step == "no master":
            sample.insert(db, "branch", episode_version_id=version, voices={"host_a": "warm"})


def test_real_changes_are_refused_not_only_repeats(db: Connection) -> None:
    live, draft = sample.episode(db, published=True), sample.episode(db, published=False)
    other = sample.segment(db)
    changes: list[tuple[str, dict[str, object]]] = [
        ("update episode_version set published_at = null where id = :i", {"i": live.version}),
        ("update episode_version set title = 'New' where id = :i", {"i": live.version}),
        ("update chapter set title = 'New' where episode_version_id = :i", {"i": live.version}),
        (
            "update chapter set episode_version_id = :to, number = 2 where episode_version_id = :i",
            {"i": draft.version, "to": live.version},
        ),
        ("update segment_version set speaker_id = 'x' where id = :i", {"i": live.segment}),
        ('update branch set voices = \'{"a": "b"}\' where id = :i', {"i": live.master}),
        (
            "update branch set episode_version_id = :to where id = :i",
            {"i": live.copy, "to": draft.version},
        ),
        ("update playlist_item set order_key = 'z' where id = :i", {"i": live.master_item}),
        (
            "update playlist_item set segment_version_id = :to where id = :i",
            {"i": live.master_item, "to": other},
        ),
        (
            "update playlist_item set branch_id = :to, order_key = 'z' where id = :i",
            {"i": live.master_item, "to": live.copy},
        ),
    ]
    for statement, values in changes:
        refused(db, statement, **values)


def test_a_temporary_table_does_not_hide_the_real_one(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    db.execute(text("create temp table episode_version (id uuid, published_at timestamptz)"))
    db.execute(
        text("create temp table branch (id uuid, episode_version_id uuid, listener_id uuid)")
    )
    refused(db, "delete from playlist_item where id = :i", i=rows.master_item)
    refused(db, "update chapter set title = 'New' where episode_version_id = :i", i=rows.version)
    refused(db, "delete from public.branch where id = :i", i=rows.master)


def test_every_function_fixes_its_search_path(db: Connection) -> None:
    query = """select p.proname from pg_proc p where p.pronamespace = 'public'::regnamespace
      and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')
      and not coalesce(p.proconfig, '{}') @> array['search_path=public, pg_temp']"""
    assert list(db.execute(text(query)).scalars()) == []


def test_a_copy_cannot_become_the_master(db: Connection) -> None:
    rows = sample.episode(db, published=True)
    refused(db, "update branch set listener_id = null where id = :id", id=rows.copy)


def test_the_application_cannot_switch_protection_off(db: Connection) -> None:
    for statement in (
        "alter table segment_version disable trigger all",
        "drop trigger protect_segment_version on segment_version",
        "truncate segment_version cascade",
        "set session_replication_role = replica",
    ):
        with pytest.raises(DBAPIError, match=r"must be owner|permission denied"), db.begin_nested():
            db.execute(text(statement))


def test_drafts_and_listener_copies_can_still_change(db: Connection) -> None:
    draft = sample.episode(db, published=False)
    live = sample.episode(db, published=True)
    db.execute(text("update episode_version set title = 'New' where id = :i"), {"i": draft.version})
    db.execute(
        text("update chapter set title = 'New' where number = 1 and episode_version_id = :i"),
        {"i": draft.version},
    )
    for item in (draft.master_item, live.copy_item):
        db.execute(text("update playlist_item set end_sentence = 2 where id = :i"), {"i": item})
        result = db.execute(text("delete from playlist_item where id = :i"), {"i": item})
        assert result.rowcount == 1
    result = db.execute(text("update branch set version = 2 where id = :i"), {"i": live.copy})
    assert result.rowcount == 1


def test_an_edit_cannot_slip_in_while_publishing(engine: Engine) -> None:
    """The edit waits for the publication, then is refused."""
    with engine.connect() as setup:
        rows = sample.episode(setup, published=False)
        setup.commit()
    try:
        with engine.connect() as publisher, engine.connect() as editor:
            publisher.execute(
                text("update episode_version set published_at = now() where id = :i"),
                {"i": rows.version},
            )
            editor.execute(text("set lock_timeout = '200ms'"))
            with pytest.raises(DBAPIError, match="lock timeout"):
                editor.execute(
                    text("delete from playlist_item where id = :i"), {"i": rows.master_item}
                )
            editor.rollback()
            publisher.commit()
            refused(editor, "delete from playlist_item where id = :i", i=rows.master_item)
            editor.rollback()
    finally:
        with engine.begin() as owner:
            owner.execute(text("truncate episode_version, segment_version cascade"))
