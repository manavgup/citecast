"""Does background jobs in a real worker process that ends itself in the middle of a kind of job.

python -m api.tests.stop_making <kind of job> <before | saving | after>
"""

import os
import sys
from hashlib import sha256
from typing import Any

from sqlalchemy import Connection

from api.database import engine
from api.speech import audio
from workers import queue
from workers.main import HANDLERS


def stop() -> None:
    print("stopped", flush=True)
    os._exit(9)


def stopping(kind: str, when: str) -> queue.Handler:
    real = HANDLERS["background"][kind]

    def handler(payload: dict[str, Any]) -> queue.Commit:
        commit = real(payload)
        if when == "before":
            stop()

        def save(connection: Connection) -> None:
            commit(connection)
            stop()

        return save if when == "saving" else commit

    return handler


def main(kind: str, when: str) -> None:
    # As in the `maker` fixture: levelling and encoding take most of the time.
    audio.finish = audio.Finished
    audio.for_player = lambda samples: b"not encoded" + sha256(samples).digest()
    handlers = HANDLERS["background"] | {kind: stopping(kind, when)}
    while True:
        job = queue.take_job(engine(), "background", list(handlers), hold=1)
        if job is None:
            sys.exit("There was no such job.")
        queue._finish(engine(), job, handlers[job.kind](job.payload))  # pyright: ignore[reportPrivateUsage]
        if job.kind == kind and when == "after":
            stop()


if __name__ == "__main__":
    main(*sys.argv[1:])
