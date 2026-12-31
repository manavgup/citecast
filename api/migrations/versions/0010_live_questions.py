"""Live questions: how far an answer is, the checked answer itself, and recordings (ES-10)."""

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"


def upgrade() -> None:
    op.execute("""
alter table question add column step text
  check (step in ('finding', 'answering', 'checking', 'speaking'));
-- The checked answer, so that a restart does not write it again.
alter table question add column work jsonb;
-- Each try counts for the limit of an hour.
alter table question add column retries int not null default 0;

create table voice_clip (
  id          uuid primary key,
  branch_id   uuid not null references branch(id) on delete cascade,
  audio       bytea,
  state       text not null check (state in
                ('listening', 'heard', 'unsure', 'nothing_heard', 'failed')),
  text        text,
  created_at  timestamptz not null default now(),
  -- A recording is gone as soon as there is a result (ASK-017).
  check (state = 'listening' or audio is null)
);
create index voice_clip_branch on voice_clip (branch_id);
grant select, insert, update, delete on voice_clip to citecast_app;
""")


def downgrade() -> None:
    op.execute("drop table voice_clip")
    op.execute("alter table question drop column work, drop column step, drop column retries")
