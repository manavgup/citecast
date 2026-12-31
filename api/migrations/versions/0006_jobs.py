"""The job queue (ES-03 section 9). Two pools, so live questions never wait behind bulk work."""

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"


def upgrade() -> None:
    op.execute("""
create table job (
  id            uuid primary key,
  pool          text not null check (pool in ('live', 'background')),
  kind          text not null check (kind <> ''),
  payload       jsonb not null,
  key           text not null unique,        -- the same work is queued once
  state         text not null default 'queued'
                check (state in ('queued', 'running', 'done', 'failed')),
  attempts      int  not null default 0 check (attempts >= 0),
  max_attempts  int  not null check (max_attempts > 0),
  run_after     timestamptz not null default now(),
  lease         uuid,                        -- which worker run holds the job
  lease_until   timestamptz,
  error         text,
  created_at    timestamptz not null default now(),
  finished_at   timestamptz,
  check (attempts <= max_attempts),
  check ((state = 'running') = (lease is not null and lease_until is not null)),
  check ((state in ('done', 'failed')) = (finished_at is not null))
);
create index job_waiting on job (pool, run_after) where state in ('queued', 'running');

grant select, insert, update, delete on job to citecast_app;
""")


def downgrade() -> None:
    op.execute("drop table job")
