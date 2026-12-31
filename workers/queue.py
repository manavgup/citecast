"""A job queue in PostgreSQL.

A worker holds a job for a short time and keeps renewing that hold. If the worker stops, the hold
runs out and another worker takes the job. Work is split in two: the slow part, and a commit that
saves the result. The commit and "this job is done" are one transaction, and it goes through only
if this worker still holds the job. So the result is saved once, even if two workers did the work.

Python cannot stop work that hangs. A worker whose job runs past its limit therefore ends its own
process, and the process is started again.
"""

import json
import logging
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

Pool = Literal["live", "background"]
Commit = Callable[[Connection], None]
# Does the slow part, and returns the step that saves the result.
Handler = Callable[[dict[str, Any]], Commit]
# Called after a job's last try, in the transaction that marks it as failed.
GaveUp = Callable[[Connection, "Job", Exception], None]

TRIES: dict[Pool, int] = {"live": 2, "background": 3}
HOLD_SECONDS: dict[Pool, float] = {"live": 10, "background": 60}
RETRY_SECONDS: dict[Pool, float] = {"live": 0, "background": 5}
# For a whole job. The speech service has its own, shorter limit for each line (ES-03 section 9).
LIMIT_SECONDS: dict[Pool, float] = {"live": 60, "background": 900}

log = logging.getLogger(__name__)


class LostHoldError(Exception):
    """Another worker has taken this job, so this result must not be saved."""


@dataclass(frozen=True)
class Job:
    id: UUID
    kind: str
    payload: dict[str, Any]
    lease: UUID
    attempts: int
    max_attempts: int


def add_job(
    connection: Connection,
    pool: Pool,
    kind: str,
    payload: dict[str, Any],
    *,
    key: str,
    delay: float = 0,
) -> bool:
    """Queues work in the caller's transaction. False if the same key was queued before.

    A key is never used again, even after its job failed. A retry that a person asks for needs a
    new key.
    """
    added = connection.execute(
        text(
            "insert into job (id, pool, kind, payload, key, max_attempts, run_after)"
            " values (:id, :pool, :kind, :payload, :key, :tries,"
            " now() + make_interval(secs => :delay)) on conflict (key) do nothing"
        ),
        {
            "id": uuid4(),
            "pool": pool,
            "kind": kind,
            "payload": json.dumps(payload),
            "key": key,
            "tries": TRIES[pool],
            "delay": delay,
        },
    )
    return added.rowcount == 1


def key_after_failures(connection: Connection, key: str) -> str:
    """The same key while its job waits, runs or is done, and a new one once it has failed."""
    query = "select count(*) from job where state = 'failed' and (key = :key or key like :again)"
    failed = connection.execute(text(query), {"key": key, "again": f"{key}#%"}).scalar_one()
    return f"{key}#{failed}" if failed else key


def take_job(engine: Engine, pool: Pool, kinds: list[str], hold: float) -> Job | None:
    """Takes the oldest job that is ready, or whose worker has stopped."""
    with engine.begin() as connection:
        connection.execute(
            # A locked row belongs to a worker that is saving its result now, so leave it alone.
            text("""
                update job set state = 'failed', error = 'WorkerStopped', finished_at = now(),
                       lease = null, lease_until = null
                where id in (
                  select id from job
                  where pool = :pool and state = 'running' and lease_until < now()
                    and attempts >= max_attempts
                  for update skip locked)
            """),
            {"pool": pool},
        )
        row = connection.execute(
            text("""
                update job set state = 'running', attempts = attempts + 1, lease = :lease,
                       lease_until = clock_timestamp() + make_interval(secs => :hold)
                where id = (
                  select id from job
                  where pool = :pool and kind = any(:kinds) and attempts < max_attempts
                    and ((state = 'queued' and run_after <= now())
                         or (state = 'running' and lease_until < now()))
                  order by run_after, created_at
                  for update skip locked limit 1)
                returning id, kind, payload, lease, attempts, max_attempts
            """),
            {"pool": pool, "kinds": kinds, "lease": uuid4(), "hold": hold},
        ).one_or_none()
    return Job(*row) if row else None


def _end_process() -> None:
    os._exit(1)


class _Holder:
    """Renews the hold on a job while it runs, and ends the process if it runs for too long."""

    def __init__(
        self, engine: Engine, job: Job, hold: float, limit: float, too_long: Callable[[], None]
    ) -> None:
        self._engine, self._job, self._hold = engine, job, hold
        self._limit, self._too_long = limit, too_long
        self._finished = threading.Event()
        self.saving = threading.Event()
        self._renewer = threading.Thread(target=self._renew, daemon=True)
        # On its own thread, because renewing can also get stuck.
        self._watcher = threading.Thread(target=self._watch, daemon=True)

    def __enter__(self) -> "_Holder":
        self._renewer.start()
        self._watcher.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._finished.set()
        self._watcher.join()
        self._renewer.join(timeout=5)

    def _watch(self) -> None:
        if not self._finished.wait(self._limit):
            log.error("Job %s ran for too long. This worker will stop.", self._job.id)
            self._too_long()

    def _renew(self) -> None:
        # While the result is being saved, that transaction already keeps other workers away.
        while not self._finished.wait(self._hold / 3) and not self.saving.is_set():
            try:
                with self._engine.begin() as connection:
                    held = connection.execute(
                        text(
                            "update job set lease_until = clock_timestamp()"
                            " + make_interval(secs => :hold) where id = :id and lease = :lease"
                        ),
                        {"id": self._job.id, "lease": self._job.lease, "hold": self._hold},
                    )
                if held.rowcount != 1:
                    return
            except SQLAlchemyError:
                log.warning("Could not renew the hold on job %s. Trying again.", self._job.id)


def _finish(engine: Engine, job: Job, commit: Commit) -> None:
    with engine.begin() as connection:
        # First, so that no other worker can take the job while the result is being saved.
        done = connection.execute(
            text(
                "update job set state = 'done', finished_at = now(), lease = null,"
                " lease_until = null where id = :id and lease = :lease"
            ),
            {"id": job.id, "lease": job.lease},
        )
        if done.rowcount != 1:
            raise LostHoldError(str(job.id))
        commit(connection)


def give_back(
    engine: Engine, pool: Pool, job: Job, error: Exception, gave_up: GaveUp | None = None
) -> None:
    """Queues the job again after a growing delay, unless trying again would not help."""
    last = job.attempts >= job.max_attempts or not getattr(error, "retry", True)
    delay = RETRY_SECONDS[pool] * 4 ** (job.attempts - 1)
    with engine.begin() as connection:
        given = connection.execute(
            text("""
                update job set state = :state, lease = null, lease_until = null, error = :error,
                       run_after = now() + make_interval(secs => :delay),
                       finished_at = case when :last then now() end
                where id = :id and lease = :lease
            """),
            {
                "id": job.id,
                "lease": job.lease,
                "state": "failed" if last else "queued",
                "last": last,
                "delay": delay,
                # The kind of error only. Its message could repeat what a listener wrote.
                "error": type(error).__name__,
            },
        )
        if last and gave_up and given.rowcount == 1:
            gave_up(connection, job, error)


def work_once(
    engine: Engine,
    pool: Pool,
    handlers: Mapping[str, Handler],
    hold: float | None = None,
    limit: float | None = None,
    too_long: Callable[[], None] = _end_process,
    gave_up: GaveUp | None = None,
) -> bool:
    """Does one job. False if there was none."""
    hold = hold or HOLD_SECONDS[pool]
    job = take_job(engine, pool, list(handlers), hold)
    if job is None:
        return False
    with _Holder(engine, job, hold, limit or LIMIT_SECONDS[pool], too_long) as holder:
        try:
            commit = handlers[job.kind](job.payload)
            holder.saving.set()
            _finish(engine, job, commit)
        except LostHoldError:
            log.warning("Job %s was taken by another worker. Its result was not saved.", job.id)
        except Exception as error:
            log.warning("Job %s failed on try %s: %s", job.id, job.attempts, type(error).__name__)
            give_back(engine, pool, job, error, gave_up)
    return True


def work(
    engine: Engine,
    pool: Pool,
    handlers: Mapping[str, Handler],
    stop: threading.Event,
    hold: float | None = None,
    limit: float | None = None,
    gave_up: GaveUp | None = None,
) -> None:
    """Does jobs until asked to stop. A job in progress is finished first."""
    pause = 0.1 if pool == "live" else 1.0
    while not stop.is_set():
        if not work_once(engine, pool, handlers, hold, limit, gave_up=gave_up):
            stop.wait(pause)
