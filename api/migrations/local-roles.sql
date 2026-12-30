-- Local machine only. Runs before every start, so it must be safe to repeat.
-- The API and workers sign in as citecast_api, which has the rights of citecast_app and does
-- not own the tables.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'citecast_app') then
    create role citecast_app nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'citecast_api') then
    create role citecast_api login password 'citecast' in role citecast_app;
  end if;
end $$;

-- Tests empty their database, so they get their own.
select 'create database citecast_test'
  where not exists (select 1 from pg_database where datname = 'citecast_test') \gexec
