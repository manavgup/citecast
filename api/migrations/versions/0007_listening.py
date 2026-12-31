"""What the player needs: chapter audio, a question's result, and the parts of a sample episode
that have no tables of their own yet."""

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"


def upgrade() -> None:
    op.execute("""
-- One file for each chapter's script, in one set of voices from one
-- engine (ES-01 section 3.2, decision D23).
create table chapter_audio (
  episode_version_id  uuid not null,
  chapter             int  not null,
  voices              jsonb not null,
  provider            text not null,
  file_ref            text not null,
  duration_ms         int  not null check (duration_ms > 0),
  starts              jsonb not null check (jsonb_typeof(starts) = 'object'),
  created_at          timestamptz not null default now(),
  primary key (episode_version_id, chapter, voices, provider),
  foreign key (episode_version_id, chapter) references chapter (episode_version_id, number)
);
-- Finished audio never changes (SPK-009).
grant select, insert on chapter_audio to citecast_app;

-- Source passages and prepared answers of hand-written episodes, until documents (ES-04) and live
-- answers (ES-10) have tables. Publishing protects it like the rest of the row.
alter table episode_version add column sample jsonb not null default '{}'
  check (jsonb_typeof(sample) = 'object');

alter table question add column result jsonb;
alter table question add column changed_at timestamptz not null default now();
""")


def downgrade() -> None:
    op.execute("alter table question drop column changed_at")
    op.execute("alter table question drop column result")
    op.execute("alter table episode_version drop column sample")
    op.execute("drop table chapter_audio")
