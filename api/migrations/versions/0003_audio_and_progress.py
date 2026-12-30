"""Audio renders (ES-03 section 8) and listening progress (ES-01 section 7)."""

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"


def upgrade() -> None:
    op.execute("""
create table audio_render (
  id                  uuid primary key,
  segment_version_id  uuid not null references segment_version(id),
  voice               text not null,
  provider            text not null,
  model_version       text not null,
  cache_key           text not null,
  script_text         text not null,
  spoken_text         text not null,
  file_ref            text,
  timings_ref         text,
  duration_ms         int check (duration_ms > 0),
  checksum            text,
  state               text not null check (state in ('queued', 'rendering', 'finished', 'failed')),
  error               text,
  created_at          timestamptz not null default now(),
  constraint finished_has_a_file check (
    state <> 'finished'
    or num_nulls(file_ref, timings_ref, duration_ms, checksum) = 0)
);
create unique index one_render on audio_render (segment_version_id, cache_key);

create table listening_progress (
  branch_id           uuid not null references branch(id),
  device_id           uuid not null,
  segment_version_id  uuid not null references segment_version(id),
  sentence_id         text not null,
  word                int  not null check (word >= 0),
  percent             int  not null check (percent between 0 and 100),
  saved_at            timestamptz not null default now(),
  primary key (branch_id, device_id)
);
create trigger check_has_listener before insert or update on listening_progress
  for each row execute function check_has_listener();
""")


def downgrade() -> None:
    op.execute("drop table listening_progress")
    op.execute("drop table audio_render")
