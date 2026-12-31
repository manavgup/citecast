"""The connection to PostgreSQL."""

import os
from functools import cache

from sqlalchemy import Engine, create_engine


@cache
def engine() -> Engine:
    return create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
