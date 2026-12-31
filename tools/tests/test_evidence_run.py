"""`make evidence` with stand-ins for Docker and the browser: the test model never stays on."""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

from tools.check_specs import ROOT

DOCKER = """#!/bin/sh
echo "$MODEL_PROVIDER $*" >> "$LOG"
"""
NODE = """#!/bin/sh
case "$1" in *studio*) touch "$LOG.studio"; [ "$STUDIO" = waits ] && sleep 20; exit 3;; esac
"""


@pytest.mark.parametrize("studio", ["fails", "waits"])
def test_the_app_is_put_back(tmp_path: Path, studio: str) -> None:
    make = shutil.which("make")
    assert make
    shutil.copy(ROOT / "Makefile", tmp_path)
    (tmp_path / "web").mkdir()
    (tmp_path / "bin").mkdir()
    for name, text in (("docker", DOCKER), ("node", NODE)):
        (tmp_path / "bin" / name).write_text(text)
        (tmp_path / "bin" / name).chmod(0o755)
    log = tmp_path / "log"
    path = f"{tmp_path / 'bin'}:{os.environ['PATH']}"
    env = os.environ | {"PATH": path, "LOG": str(log), "STUDIO": studio, "MODEL_PROVIDER": "own"}
    run = subprocess.Popen(
        [make, "evidence"], cwd=tmp_path, env=env, start_new_session=True
    )
    if studio == "waits":
        end = time.monotonic() + 15
        while not Path(f"{log}.studio").exists():
            assert time.monotonic() < end
            time.sleep(0.05)
        os.killpg(run.pid, signal.SIGINT)  # what Ctrl-C does
    assert run.wait(15) != 0
    ups = [line for line in log.read_text().splitlines() if "compose up" in line]
    assert ups == ["fake compose up --wait", "own compose up --wait"]
