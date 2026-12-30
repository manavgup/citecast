"""Runs database changes against DATABASE_URL."""

import os

from alembic import context
from sqlalchemy import create_engine, pool

if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported.")

engine = create_engine(os.environ["DATABASE_URL"], poolclass=pool.NullPool)
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
