"""Every database change must run forwards, back, and forwards again."""

import os

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text

URL = os.environ.get("DATABASE_URL")
CI = os.environ.get("CI") == "true"

# Tables, columns, constraints, indexes, triggers, functions and types that the project owns.
SCHEMA = """
select 'column', table_name || '.' || column_name, data_type || is_nullable
    || coalesce(column_default, '')
  from information_schema.columns
  where table_schema = 'public' and table_name <> 'alembic_version'
union all select 'table', tablename, tableowner::text from pg_tables
  where schemaname = 'public' and tablename <> 'alembic_version'
union all select 'constraint', conrelid::regclass::text || '.' || conname,
    pg_get_constraintdef(oid)
  from pg_constraint
  where connamespace = 'public'::regnamespace and conrelid::regclass::text <> 'alembic_version'
union all select 'index', indexname, indexdef from pg_indexes
  where schemaname = 'public' and tablename <> 'alembic_version'
union all select 'trigger', tgname, pg_get_triggerdef(oid) from pg_trigger where not tgisinternal
union all select 'function', p.oid::regprocedure::text, p.prosrc from pg_proc p
  where p.pronamespace = 'public'::regnamespace
  and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')
union all select 'type', t.typname, t.typtype::text from pg_type t
  where t.typnamespace = 'public'::regnamespace and t.typtype in ('e', 'd')
order by 1, 2
"""


def snapshot(url: str) -> list[tuple[str, ...]]:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(SCHEMA))]
    finally:
        engine.dispose()


def test_each_migration_runs_forwards_and_back() -> None:
    if not URL:
        if CI:
            pytest.fail("DATABASE_URL is missing, so migrations were not tested.")
        pytest.skip("Set DATABASE_URL to test migrations.")
    assert "localhost" in URL or "127.0.0.1" in URL, "This test empties the database."

    config = Config("alembic.ini")
    scripts = ScriptDirectory.from_config(config)
    assert len(scripts.get_heads()) == 1, "Two migrations share a parent. Join them."

    command.downgrade(config, "base")
    for script in reversed(list(scripts.walk_revisions())):
        before = snapshot(URL)
        command.upgrade(config, script.revision)
        after = snapshot(URL)
        command.downgrade(config, "-1")
        assert snapshot(URL) == before, f"{script.revision} does not undo itself."
        command.upgrade(config, script.revision)
        assert snapshot(URL) == after, f"{script.revision} differs the second time."
