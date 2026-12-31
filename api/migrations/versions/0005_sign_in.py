"""Basic sign-in: listeners and their sessions. ES-08 replaces it with the organization's own."""

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"


def upgrade() -> None:
    op.execute("""
create table listener (
  id             uuid primary key,
  name           text not null unique check (name <> ''),
  password_hash  text not null
);

-- Only a hash of the token is kept, so a copy of this table does not let anyone sign in.
create table session (
  token_hash   bytea primary key,
  listener_id  uuid not null references listener(id) on delete cascade,
  expires_at   timestamptz not null
);
create index session_listener on session (listener_id);

grant select, insert, update, delete on listener, session to citecast_app;
""")


def downgrade() -> None:
    op.execute("drop table session")
    op.execute("drop table listener")
