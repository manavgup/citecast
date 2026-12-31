"""A real worker process with one slow job, so tests can stop it partway.

python -m workers.tests.slow_worker <seconds of work> [hold] [limit] [seconds of saving]
"""

import sys
import time
from typing import Any

from sqlalchemy import Connection, text

from workers.main import run
from workers.queue import Commit

ARGUMENTS = [float(argument) for argument in sys.argv[1:]]
WORK, HOLD, LIMIT, SAVE = ARGUMENTS + [1.0, 1.0, 60.0, 0.0][len(ARGUMENTS) :]


def slow(payload: dict[str, Any]) -> Commit:
    print("working", flush=True)
    time.sleep(WORK)
    print("saving", flush=True)

    def commit(connection: Connection) -> None:
        connection.execute(
            text("insert into queue_test_result (key, worker) values (:key, :worker)"),
            {"key": payload["key"], "worker": sys.argv[1]},
        )
        print("result written", flush=True)
        time.sleep(SAVE)

    return commit


if __name__ == "__main__":
    run("live", {"slow": slow}, HOLD, LIMIT)
