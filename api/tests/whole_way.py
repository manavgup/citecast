"""One podcast the whole way, with real worker processes, and a log that a person can read.

    DATABASE_URL=... python -m api.tests.whole_way

A document is added, its claims are read, the outline is approved, chapters are written, checked and
voiced, the lines are reviewed, the podcast is published and then played as a listener does. Then
again, with workers that are killed on the way. The document is invented, the model gives canned
replies and the voices are test tones, so this shows that the parts work together. It says nothing
about how good a real model's script is. It empties the database.
"""

import os
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Generator
from contextlib import contextmanager

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text

from api.access import test_users
from api.speech import audio
from api.tests.api_client import PASSWORD, client
from api.tests.listening import Player, empty
from api.tests.making import Maker, count, manual

# A short hold, so that the next worker does not wait a minute for the job of a dead one.
WORKER = "from workers.main import *; run('background', HANDLERS['background'], hold=2)"
Log = Callable[[str], None]


@contextmanager
def worker(stuck_at: str = "") -> Generator[subprocess.Popen[bytes]]:
    """With "stuck_at", it never finishes a job of that kind, so a test can stop it there."""
    code = WORKER
    if stuck_at:
        code = WORKER.replace(
            "run(",
            f"import time; h = HANDLERS['background'];"
            f" real = h['{stuck_at}'];"
            f" h['{stuck_at}'] = lambda p: (real(p), time.sleep(600)); run(",
            1,
        )
    process = subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        yield process
    finally:
        process.kill()
        process.wait()


def wait(maker: Maker, done: Callable[[], bool], what: str, seconds: float = 1500) -> None:
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, f"Too long: {what}. {maker.making['needs']}"
        time.sleep(0.3)


def waits(maker: Maker) -> bool:
    now = maker.making
    assert now["status"] != "failed", now["needs"]
    return now["status"] in ("needs_you", "ready")


def kill_during(maker: Maker, kind: str, log: Log) -> None:
    """Starts a worker and kills it while it does this kind of job."""
    running = "select count(*) from job where kind = :kind and state = 'running'"
    with worker(kind) as process:
        wait(maker, lambda: count(maker.engine, running, kind=kind) > 0, f"no {kind}", 120)
        process.send_signal(signal.SIGKILL)
        process.wait()
    log(f"Killed a worker during {kind}. It had saved nothing of that job.")


def journey(maker: Maker, sentences: int, minutes: int, log: Log, *, kill: bool = False) -> None:
    before = time.monotonic()
    maker.add(manual(sentences))
    shown = maker.http.get(f"/collections/{maker.collection}").json()["documents"][0]
    log(f"Document read: {shown['name']}, {shown['usable_words']} usable words, {shown['state']}")
    maker.start(minutes=minutes)
    log(f"Podcast started: {minutes} minutes wanted")
    if kill:
        kill_during(maker, "extract_claims", log)
    with worker():
        wait(maker, lambda: waits(maker), "the outline")
    plan = maker.making
    claims = count(maker.engine, "select count(*) from claim")
    log(f"Claims read: {claims}. The longest podcast is {plan['limits']['maximum']} minutes")
    for one in plan["outline"]["chapters"]:
        log(f"  Outline {one['number']}. {one['title']}: {len(one['claims'])} claims")
    maker.approve("outline")
    log("Outline approved by ana")
    if kill:
        kill_during(maker, "write_chapter", log)
        kill_during(maker, "chapter_audio", log)
    with worker():
        wait(maker, lambda: waits(maker), "the chapters")
    now = maker.making
    assert now["status"] == "ready", now["needs"]
    lines = maker.lines
    for one in now["chapters"]:
        length = one["duration_ms"] / 60_000
        log(f"  Chapter {one['number']}: {one['lines']} lines checked and voiced, {length:.1f} min")
    total = now["duration_ms"] / 60_000
    log(f"Ready to review: {total:.1f} minutes, {len(lines)} lines.")
    approved = 0
    for one in now["chapters"]:
        approved += maker.do(f"chapters/{one['number']}/approve", status=200)["approved"]
    log(f"Reviewed: {approved} factual lines approved, {len(lines) - approved} links need none")
    maker.approve("script")
    maker.approve("publication", "me")
    log("Script approved, and published for ana only")

    listed = maker.http.get("/episodes").json()["episodes"][0]
    log(f"In the list: {listed['title']!r}. {listed['label']}")
    player = Player(maker.http, maker.engine, listed["id"]).open()
    segments = [item["segment_version_id"] for item in player.items]
    assert segments == [line["id"] for line in lines]
    played = 0.0
    for chapter in player.playlist["chapters"]:
        file = maker.http.get(chapter["audio"]["url"])
        assert file.status_code == 200 and file.content[4:8] == b"ftyp"
        seconds = _seconds(file.content)
        planned = now["chapters"][chapter["number"] - 1]["duration_ms"] / 1000
        assert abs(seconds - planned) < 0.2
        played += seconds
    cited = {c for s in player.playlist["segments"].values() for one in s for c in one["citations"]}
    assert cited <= player.playlist["passages"].keys()
    log(
        f"Played through the playlist API: {len(segments)} lines in order,"
        f" {len(player.playlist['chapters'])} AAC files, {played / 60:.1f} minutes,"
        f" {len(cited)} citations that all open a passage"
    )
    _made_once(maker, log)
    log(f"Took {time.monotonic() - before:.0f} seconds")


def _seconds(data: bytes) -> float:
    """What a player finds in the file."""
    with tempfile.NamedTemporaryFile(suffix=".m4a") as file:
        file.write(data)
        file.flush()
        ask = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0"]
        found = subprocess.run([*ask, file.name], capture_output=True, check=True)
        return float(found.stdout)


def _made_once(maker: Maker, log: Log) -> None:
    with maker.engine.connect() as connection:
        jobs = Counter(
            connection.execute(
                text("select kind from job where state = 'done' and payload ? 'run'")
            ).scalars()
        )
        unfinished = connection.execute(
            text("select count(*) from job where state <> 'done'")
        ).scalar_one()
        again = connection.execute(text("select count(*) from job where attempts > 1")).scalar_one()
    chapters = len(maker.making["chapters"])
    twice = {
        "claims": "select count(*) - count(distinct (extraction_id, position)) from claim",
        "planned claims that no line states": """
            select count(*) from planned_claim where chapter is not null and used_in is null""",
        "lines": "select count(*) - count(distinct segment_version_id) from line_check",
        "sounds": "select count(*) - count(distinct segment_version_id) from audio_render",
        "chapter files": "select count(*) - count(distinct chapter) from chapter_audio",
    }
    found = {name: count(maker.engine, query) for name, query in twice.items()}
    assert not any(found.values()) and not unfinished, found
    assert jobs["write_chapter"] == jobs["chapter_audio"] == chapters
    assert jobs["plan_episode"] == jobs["finish_episode"] == 1
    log(
        f"Nothing is lost or made twice: {chapters} chapters written, voiced and saved once each;"
        f" {again} jobs were taken over from a dead worker"
    )


def main() -> None:
    url = os.environ["DATABASE_URL"]
    assert "test" in url, "This empties the database."
    os.environ |= {
        "SPEECH_PROVIDER": "fake",
        "MODEL_PROVIDER": "fake",
        "ALLOW_TEST_MODEL": "yes",
        "FILE_SIGNING_KEY": "k" * 32,
        "TEST_USER_PASSWORD": PASSWORD,
        "FILES_DIR": tempfile.mkdtemp(prefix="whole-way-"),
    }
    command.upgrade(Config("alembic.ini"), "head")
    engine: Engine = create_engine(url)
    empty(engine)
    test_users.main()
    started = time.monotonic()

    def log(words: str) -> None:
        print(f"{time.monotonic() - started:7.1f}s  {words}", flush=True)

    log(f"Canned replies in place of a model, test tones for voices, {audio.LOUDNESS} LUFS, AAC")
    log("== 1. A podcast of 45 minutes")
    journey(Maker(client("ana"), engine), 500, 45, log)
    empty(engine)
    log("== 2. A podcast of 12 minutes, with three workers killed on the way")
    journey(Maker(client("ana"), engine), 160, 12, log, kill=True)
    empty(engine)


if __name__ == "__main__":
    main()
