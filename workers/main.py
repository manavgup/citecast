"""A worker process for one pool of jobs.

python -m workers.main live          questions only
python -m workers.main background    parsing, scripts and bulk audio
"""

import logging
import os
import signal
import sys
import threading
from types import FrameType

from sqlalchemy import text

from api.database import engine
from api.playback.answers import answer
from api.speech.audio_jobs import answer_audio, chapter_audio, voice_ahead, voice_audio
from api.speech.catalogue import catalogue_audio
from workers.queue import Handler, Pool, work

HANDLERS: dict[Pool, dict[str, Handler]] = {
    "live": {"answer": answer, "voice_ahead": voice_ahead},
    "background": {
        "answer_audio": answer_audio,
        "catalogue_audio": catalogue_audio,
        "chapter_audio": chapter_audio,
        "voice_audio": voice_audio,
    },
}


def _reserve_cores(pool: Pool) -> None:
    """Live speech keeps most cores; bulk leaves at least one free (proof A, ES-03 section 9)."""
    if "SPEECH_THREADS" in os.environ:
        return
    cores = os.cpu_count() or 2
    os.environ["SPEECH_THREADS"] = str(max(1, cores - 1) if pool == "live" else 1)


def run(
    pool: Pool,
    handlers: dict[str, Handler],
    hold: float | None = None,
    limit: float | None = None,
) -> None:
    stop = threading.Event()

    def finish(_number: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, finish)
    signal.signal(signal.SIGINT, finish)
    _reserve_cores(pool)
    with engine().connect() as connection:
        connection.execute(text("select 1 from job limit 1"))
    print(f"The {pool} worker is ready.", flush=True)
    work(engine(), pool, handlers, stop, hold, limit)
    print(f"The {pool} worker has stopped.", flush=True)


def main(arguments: list[str]) -> int:
    logging.basicConfig(level=logging.INFO)
    match arguments:
        case ["live" | "background" as pool]:
            run(pool, HANDLERS[pool])
            return 0
        case _:
            print("Name one pool: live or background", file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
