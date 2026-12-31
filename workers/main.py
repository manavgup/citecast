"""A worker process for one pool of jobs.

python -m workers.main live          questions only
python -m workers.main background    parsing, scripts and bulk audio
"""

import logging
import signal
import sys
import threading
from types import FrameType
from uuid import UUID

from sqlalchemy import Connection, text

from api.database import engine
from api.documents.jobs import embed_passages, read_document
from api.questions import clips, live
from api.review.lines import check_edited
from api.speech.audio_jobs import answer_audio, use_fallback, voice_ahead, voice_audio
from api.speech.catalogue import catalogue_audio, say_word
from api.writing.claims import extract_claims
from api.writing.making import fails_at_once
from api.writing.plan import plan_episode
from api.writing.script import write_chapter
from api.writing.speak import chapter_audio, finish_episode
from workers.queue import Handler, Job, Pool, work

HANDLERS: dict[Pool, dict[str, Handler]] = {
    "live": {
        "answer": live.answer,
        "hear_clip": clips.hear_clip,
        "forget_clip": clips.forget_clip,
        "say_word": say_word,
        "voice_ahead": voice_ahead,
    },
    "background": {
        "answer_audio": answer_audio,
        "catalogue_audio": catalogue_audio,
        "chapter_audio": chapter_audio,
        "voice_audio": voice_audio,
        "read_document": read_document,
        "embed_passages": embed_passages,
        "plan_episode": fails_at_once(plan_episode),
        "write_chapter": fails_at_once(write_chapter),
        "finish_episode": finish_episode,
        "check_line": fails_at_once(check_edited),
        "extract_claims": extract_claims,
    },
}


def gave_up(connection: Connection, job: Job, error: Exception) -> None:
    if job.kind == "answer":
        live.gave_up(connection, UUID(job.payload["question_id"]))
    elif job.kind == "hear_clip":
        clips.save(connection, UUID(job.payload["clip_id"]), "failed")
    else:
        use_fallback(connection, job, error)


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
    with engine().connect() as connection:
        connection.execute(text("select 1 from job limit 1"))
    print(f"The {pool} worker is ready.", flush=True)
    work(engine(), pool, handlers, stop, hold, limit, gave_up)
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
