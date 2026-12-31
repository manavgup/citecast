"""Questions while a long podcast is being made, with real worker processes (ES-10 section 9).

Each reply of the model takes 2 seconds here. A real model takes its own time.
"""

import subprocess
import sys
import time

import pytest

from api.tests.asking import LANTERNS, published
from api.tests.making import Maker, count, manual

WORKER = """
import sys, time
from api.models.fake import FakeModel
from workers.main import HANDLERS, run
real = FakeModel.complete
def slow(self, request):
    time.sleep(2)
    return real(self, request)
FakeModel.complete = slow
run(sys.argv[1], HANDLERS[sys.argv[1]])
"""


@pytest.mark.proves("M9.18", "T-ASK-10")
def test_questions_do_not_wait_for_episode_work(maker: Maker) -> None:
    player = published(maker)
    maker.add(manual(500), "long.md")
    maker.start(minutes=45)
    maker.work()
    maker.approve("outline")
    workers = [
        subprocess.Popen([sys.executable, "-c", WORKER, pool], stdout=subprocess.DEVNULL)
        for pool in ("background", "live")
    ]
    busy = "select count(*) from job where pool = 'background' and state = 'running'"
    try:
        end = time.monotonic() + 30
        while not count(maker.engine, busy):
            assert time.monotonic() < end, "The background worker did not start."
            time.sleep(0.2)
        # The live worker answers one first, so that starting it is not counted.
        took: list[float] = []
        for number in range(21):
            words = "Who won the chess cup in the town hall?"
            question = words if number % 2 else f"Is it true that {LANTERNS}"
            started = time.monotonic()
            answer = player.load().ask(question, player.place(2))
            assert answer.status_code == 202, answer.text
            state = "captured"
            while state in ("captured", "preparing"):
                assert time.monotonic() - started < 45
                time.sleep(0.1)
                state = player.question(answer.json()["question_id"])["state"]
            assert state == ("not_covered" if number % 2 else "inserted")
            took.append(time.monotonic() - started)
        assert count(maker.engine, busy), "The episode was finished too early to prove this."
    finally:
        for worker in workers:
            worker.kill()
            worker.wait()
    # 2 seconds for one call and 4 for two. Neither a job nor its voice was waited for.
    print([round(one, 1) for one in took[1:]])
    assert max(took[1:]) < 8, took
