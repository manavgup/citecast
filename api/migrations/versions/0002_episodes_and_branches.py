"""Episodes, listener copies, questions and events (ES-02 section 4)."""

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"

TABLES = [
    "branch_event",
    "playlist_item",
    "question",
    "branch",
    "chapter",
    "segment_version",
    "episode_version",
]


def upgrade() -> None:
    op.execute("""
create table episode_version (
  id            uuid primary key,
  episode_id    uuid not null,
  number        int  not null check (number > 0),
  title         text not null check (title <> ''),
  published_at  timestamptz,
  unique (episode_id, number)
);

create table chapter (
  episode_version_id  uuid not null references episode_version(id),
  number              int  not null check (number > 0),
  title               text not null check (title <> ''),
  primary key (episode_version_id, number)
);

create table segment_version (
  id          uuid primary key,
  segment_id  uuid not null,
  number      int  not null check (number > 0),
  speaker_id  text not null check (speaker_id <> ''),
  origin      text not null check (origin in ('script', 'acknowledgement', 'answer', 'bridge')),
  sentences   jsonb not null
              check (case when jsonb_typeof(sentences) = 'array'
                          then jsonb_array_length(sentences) > 0 else false end),
  created_at  timestamptz not null default now(),
  unique (segment_id, number)
);

create table branch (
  id                  uuid primary key,
  episode_version_id  uuid not null references episode_version(id),
  listener_id         uuid,
  version             int  not null default 1 check (version > 0),
  voices              jsonb not null
                      check (case when jsonb_typeof(voices) = 'object'
                                  then jsonb_array_length(
                                         jsonb_path_query_array(voices, '$.keyvalue()')
                                       ) between 1 and 4
                                  else false end),
  unique (id, episode_version_id)
);
create unique index one_master on branch (episode_version_id) where listener_id is null;
create unique index one_per_listener on branch (episode_version_id, listener_id)
  where listener_id is not null;

create table question (
  id                         uuid primary key,
  branch_id                  uuid not null references branch(id),
  request_id                 uuid not null,
  request_hash               text not null,
  parent_question_id         uuid,
  anchor_segment_version_id  uuid not null references segment_version(id),
  anchor_sentence_id         text not null,
  anchor_word                int  not null check (anchor_word >= 0),
  input                      text not null check (input in ('text', 'voice')),
  text                       text,
  state                      text not null check (state in (
                               'captured', 'preparing', 'inserted', 'not_covered',
                               'text_only', 'cancelled', 'failed', 'removed')),
  created_at                 timestamptz not null default now(),
  unique (branch_id, request_id),
  unique (id, branch_id),
  check (parent_question_id <> id),
  foreign key (parent_question_id, branch_id) references question (id, branch_id)
);
create index question_parent on question (parent_question_id);

create table playlist_item (
  id                  uuid primary key,
  branch_id           uuid not null,
  episode_version_id  uuid not null,
  order_key           text not null collate "C" check (order_key <> ''),
  chapter             int  not null check (chapter > 0),
  segment_version_id  uuid not null references segment_version(id),
  first_sentence      int  not null check (first_sentence >= 0),
  end_sentence        int  not null,
  question_id         uuid,
  check (first_sentence < end_sentence),
  -- Checked at the end of each statement, so one update can rewrite all the keys of a branch.
  unique (branch_id, order_key) deferrable initially immediate,
  foreign key (branch_id, episode_version_id) references branch (id, episode_version_id),
  foreign key (episode_version_id, chapter) references chapter (episode_version_id, number),
  foreign key (question_id, branch_id) references question (id, branch_id)
);
create index playlist_item_question on playlist_item (question_id);

create table branch_event (
  branch_id       uuid not null references branch(id),
  branch_version  int  not null check (branch_version > 1),
  kind            text not null check (kind in ('insert', 'remove', 'voices')),
  payload         jsonb not null,
  created_at      timestamptz not null default now(),
  primary key (branch_id, branch_version)
);

-- Every function fixes its search path. Without that, a temporary table with the same name as a
-- real one would be read instead.
create function check_playlist_item() returns trigger language plpgsql
set search_path = public, pg_temp as $$
declare
  sentence_count int;
begin
  select jsonb_array_length(sentences) into sentence_count
    from segment_version where id = new.segment_version_id;
  if new.end_sentence > sentence_count then
    raise exception 'end_sentence % is past the last sentence (%)', new.end_sentence, sentence_count
      using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger check_playlist_item before insert or update on playlist_item
  for each row execute function check_playlist_item();

create function check_has_listener() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if exists (select 1 from branch where id = new.branch_id and listener_id is null) then
    raise exception 'A master has no listener, so it has no questions, events or progress'
      using errcode = 'check_violation';
  end if;
  return new;
end $$;
create trigger check_has_listener before insert or update on question
  for each row execute function check_has_listener();
create trigger check_has_listener before insert or update on branch_event
  for each row execute function check_has_listener();
""")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"drop table {table}")
    op.execute("drop function check_playlist_item()")
    op.execute("drop function check_has_listener()")
