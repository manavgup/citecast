"""Starts everything without Docker, in the home folder and without administrator rights.

    make start-local

Needs uv and Node.js 22 or later. The database comes from an npm package and ffmpeg from a Python
package, unless ffmpeg is installed. Everything it keeps is in .local/, and only this computer can
open the app. Ctrl-C stops it all. The data stays.
"""

import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from types import FrameType

import psycopg

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / ".local"
DATABASE = "17.12.0-beta.19"  # of PostgreSQL, from @embedded-postgres
API, WEB = 8000, 3000
DATABASE_PORT = int(os.environ.get("LOCAL_DATABASE_PORT", "55432"))
OWNER = "citecast"  # The password too. Only this computer can reach it, as with Docker.


class CannotStartError(Exception):
    """The message is for the person who started it."""


def say(words: str) -> None:
    print(f"\n==> {words}", flush=True)


def run(*command: str | Path, folder: Path = ROOT, env: dict[str, str] | None = None) -> None:
    # In a group of its own, so that stopping also reaches what the step started.
    words = [str(part) for part in command]
    step = subprocess.Popen(words, cwd=folder, env=env, start_new_session=True)  # noqa: S603
    try:
        failed = step.wait()
    except KeyboardInterrupt:
        os.killpg(step.pid, signal.SIGTERM)
        raise
    if failed:
        raise CannotStartError(f"This step failed: {' '.join(str(part) for part in command[:4])}")


def check_computer() -> None:
    if os.name != "posix":
        raise CannotStartError("This works on a Mac or Linux. On Windows, use WSL or Docker.")
    if os.geteuid() == 0:
        raise CannotStartError("PostgreSQL does not run as root. Use an ordinary account.")
    node = shutil.which("node")
    if not node or not shutil.which("npm"):
        raise CannotStartError("Node.js 22 or later is missing.")
    version = subprocess.run([node, "--version"], capture_output=True, text=True, check=True).stdout  # noqa: S603
    if int(version.strip().removeprefix("v").split(".")[0]) < 22:
        raise CannotStartError(f"Node.js 22 or later is needed. This is {version.strip()}.")
    for port in (API, WEB, DATABASE_PORT):
        with socket.socket() as test:
            if test.connect_ex(("127.0.0.1", port)) == 0:
                raise CannotStartError(f"Something else uses port {port}. Stop it first.")


def get_database() -> Path:
    """The folder with PostgreSQL's programs."""
    system = "darwin" if sys.platform == "darwin" else "linux"
    chip = "arm64" if platform.machine() in ("arm64", "aarch64") else "x64"
    name = f"@embedded-postgres/{system}-{chip}"
    folder = LOCAL / "packages"
    programs = folder / "node_modules" / name / "native" / "bin"
    kept = folder / "version.txt"
    if not (programs / "initdb").exists() or not kept.exists() or kept.read_text() != DATABASE:
        say("Getting PostgreSQL from npm")
        folder.mkdir(parents=True, exist_ok=True)
        run("npm", "install", "--no-audit", "--no-fund", "--prefix", folder, f"{name}@{DATABASE}")
        kept.write_text(DATABASE)
    return programs


def get_ffmpeg() -> Path | None:
    """The folder with ffmpeg, or nothing if it is installed already."""
    if shutil.which("ffmpeg"):
        return None
    say("Getting ffmpeg from a Python package")
    code = "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"
    command = ["uv", "run", "--no-project", "--with", "imageio-ffmpeg==0.8.2", "python", "-c", code]
    found = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    if found.returncode:
        print(found.stderr, file=sys.stderr)
        raise CannotStartError("ffmpeg could not be downloaded.")
    folder = LOCAL / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    # Copied, because uv may empty its own folder.
    shutil.copy2(found.stdout.strip().splitlines()[-1], folder / "ffmpeg")
    return folder


def address(user: str) -> str:
    return f"{user}:{OWNER}@127.0.0.1:{DATABASE_PORT}/{OWNER}"


def start_database(programs: Path, started: list[subprocess.Popen[bytes]]) -> None:
    data = LOCAL / "database"
    if not (data / "PG_VERSION").exists():
        say("Making the database")
        secret = LOCAL / "password.txt"
        secret.write_text(OWNER)
        options = ["-U", OWNER, "-A", "scram-sha-256", f"--pwfile={secret}", "-E", "UTF8"]
        run(programs / "initdb", "-D", data, *options, "--locale=C")
        secret.unlink()
    options = ["-c", "listen_addresses=127.0.0.1", "-c", "unix_socket_directories="]
    command = [programs / "postgres", "-D", data, "-p", str(DATABASE_PORT), *options]
    with (LOCAL / "logs" / "database.log").open("ab") as log:
        started.append(subprocess.Popen(command, stdout=log, stderr=log, start_new_session=True))  # noqa: S603
    login = f"user={OWNER} password={OWNER} host=127.0.0.1 port={DATABASE_PORT} dbname=postgres"
    for _ in range(120):
        if started[-1].poll() is not None:
            raise CannotStartError("The database stopped. See .local/logs/database.log")
        try:
            with psycopg.connect(login, autocommit=True) as connection:
                names = connection.execute("select datname from pg_database").fetchall()
                if (OWNER,) not in names:
                    connection.execute("create database citecast")
                # The last statement of this file is for psql, and only for the tests.
                roles = (ROOT / "api/migrations/local-roles.sql").read_text(encoding="utf-8")
                connection.execute(roles.split("-- Tests empty")[0].encode())
            return
        except psycopg.OperationalError:
            time.sleep(0.5)
    raise CannotStartError("The database did not start. See .local/logs/database.log")


def read_settings() -> dict[str, str]:
    """The person's own settings, such as the language model."""
    file = ROOT / ".env"
    lines = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
    pairs = [line.split("=", 1) for line in lines if "=" in line and not line.startswith("#")]
    return {name.strip(): value.strip().strip("\"'") for name, value in pairs}


def build_web(env: dict[str, str]) -> Path:
    web = ROOT / "web"
    lock, kept = web / "package-lock.json", web / "node_modules" / ".package-lock.json"
    if not kept.exists() or kept.stat().st_mtime < lock.stat().st_mtime:
        say("Getting the web packages")
        run("npm", "ci", "--no-audit", "--no-fund", folder=web)
    say("Building the web app")
    run("npm", "run", "build", folder=web, env=env)
    ready = web / ".next" / "standalone"
    shutil.copytree(web / ".next" / "static", ready / ".next" / "static", dirs_exist_ok=True)
    return ready


def wait_for(url: str, name: str, started: list[subprocess.Popen[bytes]]) -> None:
    for _ in range(120):
        if any(one.poll() is not None for one in started):
            break
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=2):
                return
        except OSError:
            time.sleep(0.5)
    raise CannotStartError(f"{name} did not start. See .local/logs/{name}.log")


def start_all(started: list[subprocess.Popen[bytes]]) -> None:
    check_computer()
    (LOCAL / "logs").mkdir(parents=True, exist_ok=True)
    ffmpeg = get_ffmpeg()
    path = f"{ffmpeg}{os.pathsep}{os.environ['PATH']}" if ffmpeg else os.environ["PATH"]
    real = (ROOT / "speech-files" / "kokoro-v1.0-lengths.onnx").is_file()
    env = os.environ | {"SPEECH_PROVIDER": "kokoro" if real else "fake"} | read_settings()
    env |= {
        "PATH": path,
        "PYTHONUNBUFFERED": "1",
        "NEXT_TELEMETRY_DISABLED": "1",
        "DATABASE_URL": f"postgresql+psycopg://{address('citecast_api')}",
        "FILES_DIR": str(LOCAL / "files"),
        "FILE_SIGNING_KEY": "local-machine-only-not-a-secret-0000",
        "ALLOW_INSECURE_COOKIE": "true",
        "SPEECH_FILES": str(ROOT / "speech-files"),
        "TEST_USER_PASSWORD": OWNER,
        "API_ADDRESS": f"http://127.0.0.1:{API}",
    }
    start_database(get_database(), started)
    say("Preparing the data")
    python = sys.executable
    owner = env | {"DATABASE_URL": f"postgresql+psycopg://{address(OWNER)}"}
    run(python, "-m", "alembic", "upgrade", "head", env=owner)
    run(python, "-m", "api.access.test_users", env=env)
    run(python, "-m", "api.episodes.sample", env=env)
    site = build_web(env)

    def start(name: str, *command: str, folder: Path = ROOT, more: dict[str, str]) -> None:
        with (LOCAL / "logs" / f"{name}.log").open("wb") as log:
            child = subprocess.Popen(  # noqa: S603
                command, cwd=folder, env=env | more, stdout=log, stderr=log, start_new_session=True
            )
        started.append(child)

    say("Starting")
    start("api", python, "-m", "uvicorn", "api.main:app", "--port", str(API), more={})
    for pool in ("live", "background"):
        start(f"worker-{pool}", python, "-m", "workers.main", pool, more={})
    node = {"PORT": str(WEB), "HOSTNAME": "127.0.0.1"}
    start("web", "node", "server.js", folder=site, more=node)
    wait_for(f"http://127.0.0.1:{API}/ready", "api", started)
    wait_for(f"http://127.0.0.1:{WEB}", "web", started)
    say(f"Ready: http://localhost:{WEB}   Name: ana   Password: {OWNER}")
    if not real:
        print("The hosts are test tones. For voices, stop this and run: make voices")
    print("Episodes appear when their audio is ready. Ctrl-C stops everything.", flush=True)


def stop_all(started: list[subprocess.Popen[bytes]]) -> None:
    # The database last, so that the others can finish what they are saving. SIGINT makes
    # PostgreSQL close its connections and stop cleanly.
    for child in reversed(started):
        if child.poll() is None:
            child.send_signal(signal.SIGINT if child is started[0] else signal.SIGTERM)
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()


def _asked_to_stop(_number: int, _frame: FrameType | None) -> None:
    raise KeyboardInterrupt


def main() -> int:
    # Ctrl-C, being asked to stop, and closing the window.
    for kind in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(kind, _asked_to_stop)
    started: list[subprocess.Popen[bytes]] = []
    try:
        start_all(started)
        while all(child.poll() is None for child in started):
            time.sleep(1)
        print("A part stopped by itself. See .local/logs", file=sys.stderr)
        return 1
    except CannotStartError as error:
        print(f"\nCannot start. {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopping. Your data is kept.")
        return 0
    finally:
        # A second Ctrl-C must not leave parts running.
        for kind in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(kind, signal.SIG_IGN)
        stop_all(started)


if __name__ == "__main__":
    sys.exit(main())
