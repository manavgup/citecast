"""The connection to PostgreSQL."""

import os
from functools import cache

from sqlalchemy import Engine, create_engine

# Without these, a dropped connection or a stuck lock can hold a request or a worker forever.
LIMITS: dict[str, str | int] = {
    "connect_timeout": 5,
    "tcp_user_timeout": 10_000,  # milliseconds, as are the three below
    "keepalives_idle": 10,
    "keepalives_interval": 5,
    "keepalives_count": 3,
    "options": "-c statement_timeout=30000 -c lock_timeout=10000"
    " -c idle_in_transaction_session_timeout=30000",
}


@cache
def engine() -> Engine:
    return create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True, connect_args=LIMITS)
