"""A job queue in PostgreSQL.

A worker holds a job for a short time and keeps renewing that hold. If the worker stops, the hold
runs out and another worker takes the job. Work is split in two: the slow part, and a commit that
saves the result. The commit and "this job is done" are one transaction, and it goes through only
if this worker still holds the job. So the result is saved once, even if two workers did the work.
"""

import json
import logging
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

TRIES: dict[Pool, int] = {"live": 2, "background": 3}
HOLD_SECONDS: dict[Pool, float] = {"live": 10, "background": 60}
RETRY_SECONDS: dict[Pool, float] = {"live": 0, "background": 5}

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
    connection: Connection, pool: Pool, kind: str, payload: dict[str, Any], *, key: str
) -> bool:
    """Queues work in the caller's transaction. False if the same key was queued before."""
    added = connection.execute(
        text(
            "insert into job (id, pool, kind, payload, key, max_attempts)"
            " values (:id, :pool, :kind, :payload, :key, :tries) on conflict (key) do nothing"
        ),
        {
            "id": uuid4(),
            "pool": pool,
            "kind": kind,
            "payload": json.dumps(payload),
            "key": key,
            "tries": TRIES[pool],
        },
    )
    return added.rowcount == 1


def take_job(engine: Engine, pool: Pool, kinds: list[str], hold: float) -> Job | None:
    """Takes the oldest job that is ready, or whose worker has stopped."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "update job set state = 'failed', error = 'WorkerStopped', finished_at = now(),"
                " lease = null, lease_until = null where pool = :pool and state = 'running'"
                " and lease_until < now() and attempts >= max_attempts"
            ),
            {"pool": pool},
        )
        row = connection.execute(
            text("""
                update job set state = 'running', attempts = attempts + 1, lease = :lease,
                       lease_until = now() + make_interval(secs => :hold)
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


def _keep_holding(engine: Engine, job: Job, hold: float, finished: threading.Event) -> None:
    while not finished.wait(hold / 3):
        try:
            with engine.begin() as connection:
                held = connection.execute(
                    text(
                        "update job set lease_until = now() + make_interval(secs => :hold)"
                        " where id = :id and lease = :lease"
                    ),
                    {"id": job.id, "lease": job.lease, "hold": hold},
                )
            if held.rowcount != 1:
                return
        except SQLAlchemyError:
            log.warning("Could not renew the hold on job %s. Trying again.", job.id)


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


def _give_back(engine: Engine, pool: Pool, job: Job, error: Exception) -> None:
    last = job.attempts >= job.max_attempts
    delay = RETRY_SECONDS[pool] * 4 ** (job.attempts - 1)
    with engine.begin() as connection:
        connection.execute(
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


def work_once(
    engine: Engine, pool: Pool, handlers: Mapping[str, Handler], hold: float | None = None
) -> bool:
    """Does one job. False if there was none."""
    hold = hold or HOLD_SECONDS[pool]
    job = take_job(engine, pool, list(handlers), hold)
    if job is None:
        return False
    finished = threading.Event()
    keeper = threading.Thread(target=_keep_holding, args=(engine, job, hold, finished), daemon=True)
    keeper.start()
    try:
        _finish(engine, job, handlers[job.kind](job.payload))
    except LostHoldError:
        log.warning("Job %s was taken by another worker. Its result was not saved.", job.id)
    except Exception as error:
        log.warning("Job %s failed on try %s: %s", job.id, job.attempts, type(error).__name__)
        _give_back(engine, pool, job, error)
    finally:
        finished.set()
        keeper.join()
    return True


def work(
    engine: Engine,
    pool: Pool,
    handlers: Mapping[str, Handler],
    stop: threading.Event,
    hold: float | None = None,
) -> None:
    """Does jobs until asked to stop. A job in progress is finished first."""
    pause = 0.1 if pool == "live" else 1.0
    while not stop.is_set():
        if not work_once(engine, pool, handlers, hold):
            stop.wait(pause)
