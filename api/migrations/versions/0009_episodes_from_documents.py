"""Podcasts made from documents: choices, plan, ledger, review and approvals (data-model.md).

A version with a `making` row is published by people. The hand-written samples have none.
"""

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"

TABLES = [
    "approval",
    "cut_line",
    "line_edit",
    "line_review",
    "episode_person",
    "pronunciation",
    "conflict",
    "planned_claim",
    "episode_document",
    "making",
    "episode",
]
OLD_CHECK = """
create or replace function check_publication() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if new.published_at is not null and not exists (
    select 1 from branch b join playlist_item i on i.branch_id = b.id
    where b.episode_version_id = new.id and b.listener_id is null
  ) then
    raise exception 'An episode version needs a master playlist before it is published'
      using errcode = 'check_violation';
  end if;
  return new;
end $$;
"""


def upgrade() -> None:
    op.execute("""
create table episode (
  id              uuid primary key,          -- the same as episode_version.episode_id
  collection_id   uuid not null references collection(id),
  owner_id        uuid not null references listener(id),
  series_id       uuid,                      -- the ID of part 1, for every part
  part            int  not null default 1 check (part > 0),
  live_questions  boolean not null default true,
  withdrawn_at    timestamptz,
  withdrawn_why   text check (withdrawn_why in ('owner', 'document_deleted')),
  created_at      timestamptz not null default now(),
  unique (series_id, part),
  check ((withdrawn_at is null) = (withdrawn_why is null))
);
create index episode_owner on episode (owner_id);
create index episode_collection on episode (collection_id);

create table making (
  episode_version_id  uuid primary key references episode_version(id),
  goal                text not null check (goal <> ''),
  persona             text not null check (persona <> ''),
  template            text not null check (template <> ''),
  tone                text not null check (tone <> ''),
  request             text check (request <> ''),
  wanted_minutes      int  not null check (wanted_minutes > 0),
  status              text not null check (status in
                        ('draft', 'being_made', 'needs_you', 'stopped', 'failed', 'ready')),
  step                text not null check (step in
                        ('claims', 'plan', 'outline', 'chapters', 'finish', 'done')),
  run                 int  not null default 1 check (run > 0),
  needs               jsonb not null default '[]' check (jsonb_typeof(needs) = 'array'),
  limits              jsonb,
  outline             jsonb,
  made_by             text not null check (made_by <> ''),
  created_at          timestamptz not null default now()
);

create table episode_document (
  episode_version_id   uuid not null references episode_version(id),
  document_version_id  uuid not null references document_version(id) on delete cascade,
  wins                 boolean not null default false,
  created_at           timestamptz not null default now(),
  primary key (episode_version_id, document_version_id)
);
create index episode_document_version on episode_document (document_version_id);

-- The claim ledger: which chapter explains a claim, and the line that does.
create table planned_claim (
  episode_version_id  uuid not null references episode_version(id),
  claim_id            uuid not null references claim(id) on delete cascade,
  same_as             uuid,
  chapter             int check (chapter > 0),
  used_in             uuid references segment_version(id),
  created_at          timestamptz not null default now(),
  primary key (episode_version_id, claim_id),
  check (same_as <> claim_id)
);
create index planned_claim_claim on planned_claim (claim_id);

create table conflict (
  id                  uuid primary key,
  episode_version_id  uuid not null references episode_version(id),
  claim_a             uuid not null references claim(id) on delete cascade,
  claim_b             uuid not null references claim(id) on delete cascade,
  about               text not null,
  must_keep           boolean not null,
  settled             text check (settled in ('both', 'a', 'b')),
  settled_by          uuid references listener(id),   -- null: one document takes precedence
  settled_at          timestamptz,
  created_at          timestamptz not null default now(),
  unique (episode_version_id, claim_a, claim_b)
);

create table pronunciation (
  collection_id  uuid not null references collection(id) on delete cascade,
  word           text not null check (word <> ''),
  say            text not null check (say <> ''),
  added_by       uuid not null references listener(id),
  created_at     timestamptz not null default now(),
  primary key (collection_id, word)
);

create table episode_person (
  episode_id   uuid not null references episode(id),
  listener_id  uuid not null references listener(id),
  role         text not null check (role in ('reviewer', 'listener')),
  created_at   timestamptz not null default now(),
  primary key (episode_id, listener_id)
);
create index episode_person_listener on episode_person (listener_id);

create table line_review (
  episode_version_id  uuid not null references episode_version(id),
  segment_version_id  uuid not null references segment_version(id),
  reviewer_id         uuid not null references listener(id),
  overruled           text check (overruled <> ''),
  created_at          timestamptz not null default now(),
  primary key (episode_version_id, segment_version_id, reviewer_id)
);

-- A line that a person wrote. It takes its place in the playlist once it has passed the checks.
create table line_edit (
  segment_version_id  uuid primary key references segment_version(id),
  episode_version_id  uuid not null references episode_version(id),
  written_by          uuid not null references listener(id),
  created_at          timestamptz not null default now()
);
create index line_edit_version on line_edit (episode_version_id);

create table cut_line (
  episode_version_id  uuid not null references episode_version(id),
  segment_version_id  uuid not null references segment_version(id),
  chapter             int  not null check (chapter > 0),
  cut_by              uuid references listener(id),   -- null: the checks
  why                 text not null check (why <> ''),
  created_at          timestamptz not null default now(),
  primary key (episode_version_id, segment_version_id)
);

create table approval (
  id                  uuid primary key,
  episode_version_id  uuid not null references episode_version(id),
  kind                text not null check (kind in ('outline', 'script', 'publication')),
  approver_id         uuid not null references listener(id),
  content_hash        text not null check (content_hash <> ''),
  audience            text check (audience in ('me', 'shared')),
  created_at          timestamptz not null default now(),
  check ((kind = 'publication') = (audience is not null))
);
create index approval_version on approval (episode_version_id);

grant select, insert, update, delete on episode, making, episode_document, planned_claim, conflict,
  pronunciation, episode_person, line_review to citecast_app;
grant select, insert on line_edit, cut_line, approval to citecast_app;

-- Whoever reads the status of a podcast looks for its failed jobs.
create index job_failed on job ((payload ->> 'episode_version_id')) where state = 'failed';

-- A chapter file belongs to its lines and to how their words are said. An edited line needs a new
-- file, and the newest one counts.
alter table chapter_audio add column lines text not null default '';
alter table chapter_audio drop constraint chapter_audio_pkey;
alter table chapter_audio add constraint chapter_audio_pkey
  primary key (episode_version_id, chapter, voices, provider, lines);

create function protect_chapter_audio() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if is_published(new.episode_version_id) and exists (
    select 1 from making where episode_version_id = new.episode_version_id
  ) then
    perform refuse('The audio of a published episode version');
  end if;
  return new;
end $$;
create trigger protect_chapter_audio before insert on chapter_audio
  for each row execute function protect_chapter_audio();

-- Says what is still missing before a version may be published. Null: nothing.
create function publication_gap(wanted uuid) returns text language sql stable
set search_path = public, pg_temp as $$
  with line as (
    select i.segment_version_id as id from playlist_item i join branch b on b.id = i.branch_id
    where b.episode_version_id = wanted and b.listener_id is null
  )
  select case
    when not exists (select 1 from line) then 'no_lines'
    when not exists (select 1 from making where episode_version_id = wanted) then null
    when exists (select 1 from conflict where episode_version_id = wanted
                 and must_keep and settled is null) then 'conflict'
    when exists (
      select 1 from line where not exists (
        select 1 from line_check c where c.segment_version_id = line.id and c.result = 'passed'
      ) and not exists (
        select 1 from line_review r where r.episode_version_id = wanted
          and r.segment_version_id = line.id and r.overruled is not null
          and exists (select 1 from line_check c where c.segment_version_id = line.id)
      )) then 'line'
    when exists (
      select 1 from line where not exists (
        select 1 from audio_render a where a.segment_version_id = line.id
          and a.state = 'finished')) then 'silent'
    when exists (
      select 1 from chapter c where c.episode_version_id = wanted and not exists (
        select 1 from chapter_audio a where a.episode_version_id = wanted
          and a.chapter = c.number)) then 'silent'
    when (select count(distinct kind) from approval where episode_version_id = wanted) < 3
      then 'approval'
  end
$$;

-- Who may listen. Every call on a copy asks this, so taking a role away or withdrawing works at
-- once. A hand-written sample has no episode row and is open to everyone.
create function may_hear(wanted uuid, person uuid) returns boolean language sql stable
set search_path = public, pg_temp as $$
  select coalesce((
    select v.published_at is not null and (e.id is null or e.withdrawn_at is null and (
      e.owner_id = person
      or exists (select 1 from episode_person p where p.episode_id = e.id
                 and p.listener_id = person and (p.role = 'reviewer' or exists (
                   select 1 from approval a where a.episode_version_id = v.id
                     and a.audience = 'shared')))))
    from episode_version v left join episode e on e.id = v.episode_id where v.id = wanted
  ), false)
$$;

create or replace function check_publication() returns trigger language plpgsql
set search_path = public, pg_temp as $$
declare
  gap text;
begin
  if new.published_at is not null then
    gap := publication_gap(new.id);
    if gap = 'no_lines' then
      raise exception 'An episode version needs a master playlist before it is published'
        using errcode = 'check_violation';
    elsif gap is not null then
      raise exception 'This episode version cannot be published yet: %', gap
        using errcode = 'check_violation';
    end if;
  end if;
  return new;
end $$;
""")


def downgrade() -> None:
    op.execute(OLD_CHECK)
    op.execute("drop function may_hear(uuid, uuid)")
    op.execute("drop function publication_gap(uuid)")
    op.execute("drop trigger protect_chapter_audio on chapter_audio")
    op.execute("drop function protect_chapter_audio()")
    # An older version of the app keeps one file for each chapter, so the newest one stays.
    op.execute("""
        delete from chapter_audio a using chapter_audio b
        where (a.episode_version_id, a.chapter, a.voices, a.provider)
              = (b.episode_version_id, b.chapter, b.voices, b.provider)
          and (a.created_at, a.lines) < (b.created_at, b.lines)
    """)
    op.execute("alter table chapter_audio drop constraint chapter_audio_pkey")
    op.execute("""
        alter table chapter_audio add constraint chapter_audio_pkey
          primary key (episode_version_id, chapter, voices, provider)
    """)
    op.execute("alter table chapter_audio drop column lines")
    op.execute("drop index job_failed")
    for table in TABLES:
        op.execute(f"drop table {table}")
