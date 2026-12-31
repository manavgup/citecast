"""A small speech server on this machine, with the endpoint that openai_compatible.py calls.

python -m api.tests.speech_server <engine> <port> [lines before it stops answering]

It wraps an engine we already have. It gives no word times, as such servers do.
"""

import json
import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from api.speech import audio, settings
from api.speech.contract import RejectedError, SpeechProvider, SpeechRequest


class SpeechServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, engine: str, port: int = 0, lines: int | None = None) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        found = settings.read(settings.raw(), "openai_compatible").voices
        ours = settings.read(settings.raw(), engine).voices
        self.voices = {found[name]: ours[name] for name in ours}
        self.engine: SpeechProvider = settings.ADAPTERS[engine]()
        self.lines = lines  # How many more lines it says, or None for no limit
        self.asked: list[dict[str, Any]] = []
        self.answer: tuple[int, bytes] | None = None  # Sent in place of a voice, if set
        self.lock = threading.Lock()

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    server: SpeechServer  # pyright: ignore[reportIncompatibleVariableOverride]

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with self.server.lock:
            self.server.asked.append(body)
            status, data = self.server.answer or self._speak(body)
        self.send_response(status)
        if status in (301, 302, 307, 308):
            self.send_header("Location", data.decode())
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _speak(self, body: dict[str, Any]) -> tuple[int, bytes]:
        if self.path != "/v1/audio/speech" or body["response_format"] != "wav":
            return 404, b""
        if self.server.lines is not None:
            if self.server.lines == 0:
                return 503, b""
            self.server.lines -= 1
        voice = self.server.voices.get(body["voice"], "")
        try:
            made = self.server.engine.synthesize(SpeechRequest(body["input"], voice))
        except RejectedError:
            return 422, b""
        return 200, audio.wav(made.samples)

    def log_message(self, format: str, *args: Any) -> None:
        """Quiet, so that a test's output stays readable."""


@contextmanager
def running(engine: str, lines: int | None = None) -> Generator[SpeechServer]:
    server = SpeechServer(engine, lines=lines)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    limit = int(sys.argv[3]) if len(sys.argv) > 3 else None
    with SpeechServer(sys.argv[1], int(sys.argv[2]), limit) as one:
        print(f"The speech server is ready at {one.address}", flush=True)
        one.serve_forever()
