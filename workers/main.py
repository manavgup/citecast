"""A worker process. It starts, connects and stops cleanly; the job queue arrives in M2.10.

python -m workers.main live          questions only
python -m workers.main background    parsing, scripts and bulk audio
"""

import signal
import sys
import threading
from types import FrameType

from sqlalchemy import text

from api.database import engine

POOLS = ("live", "background")


def run(pool: str, stop: threading.Event) -> None:
    with engine().connect() as connection:
        connection.execute(text("select 1"))
    print(f"The {pool} worker is ready. It has no jobs to run yet.", flush=True)
    stop.wait()
    print(f"The {pool} worker has stopped.", flush=True)


def main(arguments: list[str]) -> int:
    if len(arguments) != 1 or arguments[0] not in POOLS:
        print(f"Name one pool: {' or '.join(POOLS)}", file=sys.stderr)
        return 2
    stop = threading.Event()

    def finish(_number: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, finish)
    signal.signal(signal.SIGINT, finish)
    run(arguments[0], stop)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
