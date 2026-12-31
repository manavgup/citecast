"""Creates two people for local use: ana and ben. Safe to run again.

TEST_USER_PASSWORD=... python -m api.access.test_users

It does nothing unless that password is set, so it cannot add them to a real system by accident.
"""

import os
import sys
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

from api.access.passwords import hash_password
from api.database import engine

NAMES = ("ana", "ben")


def main() -> int:
    password = os.environ.get("TEST_USER_PASSWORD")
    if not password:
        print("Set TEST_USER_PASSWORD to create the test users.", file=sys.stderr)
        return 1
    with engine().begin() as connection:
        for name in NAMES:
            connection.execute(
                text(
                    "insert into listener (id, name, password_hash) values (:id, :name, :hash)"
                    " on conflict (name) do update set password_hash = excluded.password_hash"
                ),
                {
                    "id": uuid5(NAMESPACE_URL, f"citecast:test-user:{name}"),
                    "name": name,
                    "hash": hash_password(password),
                },
            )
    print(f"Test users ready: {', '.join(NAMES)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
