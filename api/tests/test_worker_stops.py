"""A worker that dies at each step of a podcast: nothing is lost, and nothing is made twice."""

import subprocess
import sys
import time

import pytest
from sqlalchemy import text

from api.tests.making import Maker, count, manual

KINDS = ["extract_claims", "plan_episode", "write_chapter", "chapter_audio", "finish_episode"]


def die(kind: str, when: str) -> None:
    command = [sys.executable, "-m", "api.tests.stop_making", kind, when]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 9, done.stderr[-2000:]


def totals(maker: Maker) -> dict[str, int]:
    tables = "claim planned_claim chapter segment_version line_check playlist_item cut_line"
    found = {
        name: count(maker.engine, f"select count(*) from {name}")
        for name in [*tables.split(), "audio_render", "chapter_audio"]
    }
    done = "select count(*) from job where state = 'done' and kind <> 'read_document'"
    return found | {"jobs": count(maker.engine, done)}


@pytest.mark.proves("T-EPI-08", "M8.38")
def test_a_worker_that_ends_at_any_step_is_replaced(maker: Maker) -> None:
    maker.add(manual(160))
    maker.written(minutes=12)
    assert maker.making["status"] == "ready"
    expected = totals(maker)
    whole = [maker.text(line) for line in maker.lines]

    with maker.engine.begin() as owner:
        # The same document again, with nothing made from it.
        owner.execute(
            text("""
                truncate job, chapter_audio, audio_render, playlist_item, branch, chapter,
                  episode_version, segment_version, extraction, episode cascade
            """)
        )
    maker.start(minutes=12)
    for kind in KINDS:
        if kind == "write_chapter":
            maker.approve("outline")
        for when in ("before", "saving"):
            die(kind, when)
            time.sleep(1.1)  # until the hold of the dead worker runs out
        # Here the job is finished, so the next worker finds the one that it queued.
        if kind != "finish_episode":
            die(kind, "after")
    maker.work()
    assert maker.making["status"] == "ready", maker.making["needs"]
    assert totals(maker) == expected
    assert [maker.text(line) for line in maker.lines] == whole
    twice = """
        select count(*) from (select key from job where state = 'done'
          group by key having count(*) > 1) x
    """
    assert count(maker.engine, twice) == 0
