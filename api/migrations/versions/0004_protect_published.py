"""Published episodes and finished audio cannot change (BRN-001, SPK-009).

Triggers refuse the change whatever the application does. The application uses the role
citecast_app, which does not own the tables, so it cannot switch the triggers off.
"""

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"

TABLES = [
    "episode_version",
    "chapter",
    "segment_version",
    "branch",
    "question",
    "playlist_item",
    "branch_event",
    "audio_render",
    "listening_progress",
]
FUNCTIONS = [
    "protect_segment_version",
    "protect_episode_version",
    "protect_chapter",
    "protect_branch",
    "protect_playlist_item",
    "protect_audio_render",
]


def upgrade() -> None:
    op.execute("""
create function refuse(what text) returns void language plpgsql
set search_path = public, pg_temp as $$
begin
  raise exception '% cannot be changed', what using errcode = 'integrity_constraint_violation';
end $$;

-- The share lock makes a change to a draft wait for a publication in progress, and the reverse.
create function is_published(version uuid) returns boolean language plpgsql
set search_path = public, pg_temp as $$
declare
  published timestamptz;
begin
  select published_at into published from episode_version where id = version for share;
  return published is not null;
end $$;

create function is_published_master(wanted uuid) returns boolean language plpgsql
set search_path = public, pg_temp as $$
declare
  version uuid;
begin
  select episode_version_id into version from branch where id = wanted and listener_id is null;
  return version is not null and is_published(version);
end $$;

create function protect_segment_version() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  perform refuse('A segment version');
  return null;
end $$;
create trigger protect_segment_version before update or delete on segment_version
  for each row execute function protect_segment_version();

create function protect_episode_version() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if old.published_at is not null then
    perform refuse('A published episode version');
  end if;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger protect_episode_version before update or delete on episode_version
  for each row execute function protect_episode_version();

-- A published version can never be repaired, so refuse one with nothing to play.
create function check_publication() returns trigger language plpgsql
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
create trigger check_publication before insert or update on episode_version
  for each row execute function check_publication();

create function protect_chapter() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if (tg_op <> 'INSERT' and is_published(old.episode_version_id))
     or (tg_op <> 'DELETE' and is_published(new.episode_version_id)) then
    perform refuse('A chapter of a published episode version');
  end if;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger protect_chapter before insert or update or delete on chapter
  for each row execute function protect_chapter();

create function protect_branch() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if tg_op = 'UPDATE' and (new.id, new.episode_version_id, new.listener_id)
     is distinct from (old.id, old.episode_version_id, old.listener_id) then
    perform refuse('The owner or episode of a branch');
  end if;
  if (tg_op <> 'INSERT' and old.listener_id is null and is_published(old.episode_version_id))
     or (tg_op = 'INSERT' and new.listener_id is null and is_published(new.episode_version_id)) then
    perform refuse('The master of a published episode version');
  end if;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger protect_branch before insert or update or delete on branch
  for each row execute function protect_branch();

create function protect_playlist_item() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if (tg_op <> 'INSERT' and is_published_master(old.branch_id))
     or (tg_op <> 'DELETE' and is_published_master(new.branch_id)) then
    perform refuse('The master playlist of a published episode version');
  end if;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger protect_playlist_item before insert or update or delete on playlist_item
  for each row execute function protect_playlist_item();

create function protect_audio_render() returns trigger language plpgsql
set search_path = public, pg_temp as $$
begin
  if old.state = 'finished' then
    perform refuse('Finished audio');
  end if;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger protect_audio_render before update or delete on audio_render
  for each row execute function protect_audio_render();

-- Roles belong to the whole database server, so another database may already have made it.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'citecast_app') then
    create role citecast_app nologin;
  end if;
end $$;
""")
    op.execute("grant usage on schema public to citecast_app")
    op.execute(f"grant select, insert, update, delete on {', '.join(TABLES)} to citecast_app")


def downgrade() -> None:
    # The role stays, because another database on the same server may use it.
    op.execute(f"revoke all on {', '.join(TABLES)} from citecast_app")
    op.execute("revoke usage on schema public from citecast_app")
    for function in FUNCTIONS:
        op.execute(f"drop trigger {function} on {function.removeprefix('protect_')}")
        op.execute(f"drop function {function}()")
    op.execute("drop trigger check_publication on episode_version")
    op.execute("drop function check_publication()")
    op.execute("drop function is_published_master(uuid)")
    op.execute("drop function is_published(uuid)")
    op.execute("drop function refuse(text)")
