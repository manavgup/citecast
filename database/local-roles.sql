-- Local machine only. The API and workers sign in as citecast_api, which has the rights of
-- citecast_app and does not own the tables.
create role citecast_app nologin;
create role citecast_api login password 'citecast' in role citecast_app;
