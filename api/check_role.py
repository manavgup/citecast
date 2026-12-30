"""Fails if the application signs in as a role that owns tables or could take over the database."""

import sys

from sqlalchemy import Connection, text

from api.database import engine

QUERY = """
select current_user, rolsuper or rolcreaterole or rolbypassrls,
       (select count(*) from pg_tables where pg_has_role(current_user, tableowner, 'member'))
from pg_roles where rolname = current_user
"""


def problem(connection: Connection) -> str | None:
    name, powerful, owned = connection.execute(text(QUERY)).one()
    if powerful or owned:
        return f"{name} has too many rights: administrator {powerful}, owns {owned} tables"
    return None


def main() -> int:
    with engine().connect() as connection:
        found = problem(connection)
    print(found or "The application's role is limited.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
