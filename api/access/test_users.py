"""Creates two people for local use: ana and ben. Safe to run again.

TEST_USER_PASSWORD=... python -m api.access.test_users

It does nothing unless that password is set, so it cannot add them to a real system by accident.
"""

import os
import sys
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

from api.access.passwords import hash_password, matches
from api.database import engine

NAMES = ("ana", "ben")


def main() -> int:
    password = os.environ.get("TEST_USER_PASSWORD")
    if not password:
        print("Set TEST_USER_PASSWORD to create the test users.", file=sys.stderr)
        return 1
    with engine().begin() as connection:
        for name in NAMES:
            wanted = uuid5(NAMESPACE_URL, f"citecast:test-user:{name}")
            row = connection.execute(
                text("select id, password_hash from listener where name = :name for update"),
                {"name": name},
            ).one_or_none()
            if row is None:
                connection.execute(
                    text("insert into listener (id, name, password_hash) values (:id, :n, :hash)"),
                    {"id": wanted, "n": name, "hash": hash_password(password)},
                )
            elif row.id != wanted:
                print(f"{name} is a real person here. Nothing was changed.", file=sys.stderr)
                connection.rollback()
                return 1
            elif not matches(password, row.password_hash):
                connection.execute(
                    text("update listener set password_hash = :hash where id = :id"),
                    {"id": wanted, "hash": hash_password(password)},
                )
                connection.execute(
                    text("delete from session where listener_id = :id"), {"id": wanted}
                )
    print(f"Test users ready: {', '.join(NAMES)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
