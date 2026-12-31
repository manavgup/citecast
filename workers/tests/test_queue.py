"""M2.10: stopping a worker mid-job lets another finish it once."""

import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text

from workers import queue
from workers.queue import Commit, Handler, Pool, add_job, take_job, work_once

pytestmark = pytest.mark.proves("M2.10")


@pytest.fixture
def jobs(engine: Engine) -> Iterator[Engine]:
    with engine.begin() as owner:
        owner.execute(text("create table queue_test_result (key text, worker text)"))
    yield engine
    with engine.begin() as owner:
        owner.execute(text("drop table queue_test_result"))
        owner.execute(text("truncate job"))


def add(engine: Engine, key: str = "k", pool: Pool = "live", kind: str = "slow") -> bool:
    with engine.begin() as connection:
        return add_job(connection, pool, kind, {"key": key}, key=key)


def results(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(connection.execute(text("select worker from queue_test_result")).scalars())


def job(engine: Engine, key: str = "k") -> Any:
    with engine.connect() as connection:
        return connection.execute(text("select * from job where key = :k"), {"k": key}).one()


def until(check: Callable[[], bool], seconds: float = 15) -> None:
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, "This took too long."
        time.sleep(0.05)


@contextmanager
def worker(seconds: str) -> Generator[subprocess.Popen[str]]:
    command = [sys.executable, "-m", "workers.tests.slow_worker", seconds]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as process:
        try:
            yield process
        finally:
            process.kill()


def says(process: subprocess.Popen[str], word: str) -> None:
    assert process.stdout
    for line in process.stdout:
        if word in line:
            return
    pytest.fail(f"The worker stopped before it said {word}.")


def test_a_killed_worker_is_replaced_and_the_job_is_done_once(jobs: Engine) -> None:
    add(jobs)
    with worker("30") as first:
        says(first, "working")
        first.kill()
        first.wait()
        with worker("0.1"):
            until(lambda: job(jobs).state == "done")
    assert results(jobs) == ["0.1"]
    assert job(jobs).attempts == 2


def test_a_frozen_worker_that_wakes_up_cannot_save_a_second_result(jobs: Engine) -> None:
    add(jobs)
    with worker("0.5") as first:
        says(first, "working")
        first.send_signal(signal.SIGSTOP)
        with worker("0.1"):
            until(lambda: job(jobs).state == "done")
        first.send_signal(signal.SIGCONT)
        says(first, "saving")
        first.send_signal(signal.SIGTERM)
        assert first.wait(timeout=10) == 0
    assert results(jobs) == ["0.1"]


def test_a_slow_worker_keeps_its_job(jobs: Engine) -> None:
    """The work takes three times as long as one hold."""
    add(jobs)
    with worker("3") as first:
        says(first, "working")
        with worker("0.1"):
            until(lambda: job(jobs).state == "done")
    assert results(jobs) == ["3"]
    assert job(jobs).attempts == 1


def test_a_worker_asked_to_stop_finishes_its_job(jobs: Engine) -> None:
    add(jobs)
    with worker("1") as first:
        says(first, "working")
        first.send_signal(signal.SIGTERM)
        assert first.wait(timeout=10) == 0
    assert results(jobs) == ["1"]


def save(payload: dict[str, Any]) -> Commit:
    def commit(connection: Connection) -> None:
        connection.execute(
            text("insert into queue_test_result values (:k, 'here')"), {"k": payload["key"]}
        )

    return commit


def test_many_workers_do_each_job_once(jobs: Engine) -> None:
    for number in range(40):
        add(jobs, str(number))

    def drain() -> None:
        while work_once(jobs, "live", {"slow": save}):
            pass

    threads = [threading.Thread(target=drain) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    with jobs.connect() as connection:
        keys = list(connection.execute(text("select key from queue_test_result")).scalars())
    assert sorted(keys, key=int) == [str(number) for number in range(40)]


def test_pools_and_kinds_are_separate(jobs: Engine) -> None:
    add(jobs, "bulk", pool="background")
    assert work_once(jobs, "live", {"slow": save}) is False
    assert work_once(jobs, "background", {"other": save}) is False
    assert work_once(jobs, "background", {"slow": save}) is True


def test_the_same_key_is_queued_once_and_only_if_the_caller_commits(jobs: Engine) -> None:
    assert add(jobs) is True
    assert add(jobs) is False
    with jobs.connect() as connection:
        add_job(connection, "live", "slow", {}, key="undone")
        connection.rollback()
    assert work_once(jobs, "live", {"slow": save}) is True
    assert work_once(jobs, "live", {"slow": save}) is False


def broken_work(payload: dict[str, Any]) -> Commit:
    raise ValueError("What the listener wrote")


def broken_save(payload: dict[str, Any]) -> Commit:
    def commit(connection: Connection) -> None:
        save(payload)(connection)
        raise ValueError("What the listener wrote")

    return commit


@pytest.mark.parametrize("handler", [broken_work, broken_save])
@pytest.mark.parametrize(("pool", "tries"), [("live", 2), ("background", 3)])
def test_a_failing_job_is_tried_again_then_given_up(
    jobs: Engine, monkeypatch: pytest.MonkeyPatch, handler: Handler, pool: Pool, tries: int
) -> None:
    monkeypatch.setitem(queue.RETRY_SECONDS, pool, 0)
    add(jobs, pool=pool)
    for number in range(1, tries + 1):
        assert work_once(jobs, pool, {"slow": handler}) is True
        assert job(jobs).attempts == number
        assert job(jobs).state == ("failed" if number == tries else "queued")
    assert work_once(jobs, pool, {"slow": handler}) is False
    assert job(jobs).error == "ValueError"
    assert results(jobs) == []


def test_waits_grow_between_tries(jobs: Engine) -> None:
    waits: list[float] = []
    add(jobs, pool="background")
    for _ in range(2):
        work_once(jobs, "background", {"slow": broken_work})
        with jobs.begin() as connection:
            query = "select extract(epoch from run_after - now()) from job"
            waits.append(float(connection.execute(text(query)).scalar_one()))
            connection.execute(text("update job set run_after = now()"))
    assert 4 < waits[0] <= 5 and 19 < waits[1] <= 20


def test_a_job_that_keeps_stopping_its_worker_is_given_up(jobs: Engine) -> None:
    add(jobs)
    for _ in range(2):
        assert take_job(jobs, "live", ["slow"], 0.01)
        time.sleep(0.05)
    assert take_job(jobs, "live", ["slow"], 0.01) is None
    assert (job(jobs).state, job(jobs).error) == ("failed", "WorkerStopped")
