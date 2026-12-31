"""A local server with the OpenAI speech endpoint, for the second adapter's tests.

It answers POST /v1/audio/speech with a WAV of test tones, the same sound as the fake provider.
"""

import io
import json
import math
import threading
import wave
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from api.speech.contract import SAMPLE_RATE

WORD_MS, GAP_MS = 220, 60


def _tone(voice: str, words: int) -> bytes:
    pitch = 140 + (sum(voice.encode()) % 12) * 12
    frames = bytearray()
    word = SAMPLE_RATE * WORD_MS // 1000
    gap = SAMPLE_RATE * GAP_MS // 1000
    for _ in range(words):
        for n in range(word):
            sample = int(6000 * math.sin(2 * math.pi * pitch * n / SAMPLE_RATE))
            frames += sample.to_bytes(2, "little", signed=True)
        frames += bytes(2 * gap)
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(bytes(frames))
    return file.getvalue()


class _Server(ThreadingHTTPServer):
    voices: tuple[str, ...] = ()


class _Speech(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/v1/audio/speech":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            self.send_error(400)
            return
        voice = body.get("voice")
        text = body.get("input")
        server = self.server
        if not isinstance(server, _Server):
            self.send_error(500)
            return
        if not isinstance(voice, str) or not isinstance(text, str) or not text.split():
            self.send_error(400)
            return
        if voice not in server.voices:
            self.send_error(400)
            return
        audio = _tone(voice, len(text.split()))
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(audio)))
        self.end_headers()
        self.wfile.write(audio)


@contextmanager
def serve(voices: tuple[str, ...]) -> Generator[str]:
    """The base URL of a server that accepts these voices. Stops when the caller is done."""
    server = _Server(("127.0.0.1", 0), _Speech)
    server.voices = voices
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}/v1"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
