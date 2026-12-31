import os
import signal
import subprocess
import sys

import pytest
from sqlalchemy import Engine

from workers.main import main


def test_an_unknown_pool_is_refused() -> None:
    assert main(["other"]) == 2
    assert main([]) == 2


@pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="Set DATABASE_URL to test this.")
@pytest.mark.parametrize("pool", ["live", "background"])
def test_a_worker_starts_and_stops_cleanly(engine: Engine, pool: str) -> None:
    command = [sys.executable, "-m", "workers.main", pool]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as worker:
        assert worker.stdout
        assert f"The {pool} worker is ready." in worker.stdout.readline()
        worker.send_signal(signal.SIGTERM)
        assert worker.wait(timeout=10) == 0
