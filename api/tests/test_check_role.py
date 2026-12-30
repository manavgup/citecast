import os

import pytest
from sqlalchemy import create_engine, text

from api.check_role import problem


@pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="Set DATABASE_URL to test this.")
def test_an_owner_is_refused_and_a_limited_role_is_accepted() -> None:
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.connect() as connection:
        assert problem(connection) is not None
        connection.execute(text("create role limited_for_test"))
        connection.execute(text("set role limited_for_test"))
        assert problem(connection) is None
        connection.rollback()
    engine.dispose()
