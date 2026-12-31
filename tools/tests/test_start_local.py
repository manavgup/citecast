"""The parts of the start without Docker that can be tested by themselves. GitHub starts it all."""

import socket
import subprocess
import sys
from pathlib import Path

import pytest

from tools import start_local


def test_own_settings_are_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(start_local, "ROOT", tmp_path)
    assert start_local.read_settings() == {}
    lines = "# a note = ignored\n\nMODEL_NAME = one\nKEY='a=b'\nnothing\n"
    (tmp_path / ".env").write_text(lines, encoding="utf-8")
    assert start_local.read_settings() == {"MODEL_NAME": "one", "KEY": "a=b"}


def test_a_port_in_use_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("os.geteuid", lambda: 1000)
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        monkeypatch.setattr(start_local, "API", port)
        with pytest.raises(start_local.CannotStartError, match=f"port {port}"):
            start_local.check_computer()


def test_everything_that_was_started_is_stopped() -> None:
    command = [sys.executable, "-c", "import time; time.sleep(60)"]
    started = [subprocess.Popen(command, start_new_session=True) for _ in range(3)]
    start_local.stop_all(started)
    assert all(child.poll() is not None for child in started)
