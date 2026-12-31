"""Any speech server of our own that has the endpoint /v1/audio/speech.

SPEECH_ADDRESS   for example http://speech:8880
SPEECH_MODEL     the model's exact name and version, which is also sent to the server

The address must be on this machine or a private network. Anything else counts as commercial, so
the settings refuse it, and the adapter itself never connects to it. It sends no key, follows no
redirect and uses no proxy. Such servers give no word times (word_times.py finds them).
"""

import contextlib
import http.client
import ipaddress
import json
import os
import socket
import threading
import time
from functools import cached_property
from urllib.parse import SplitResult, urlsplit

from api.speech import audio
from api.speech.contract import (
    BadOutputError,
    Capabilities,
    NotAllowedError,
    RejectedError,
    SpeechRequest,
    SpeechResult,
    UnavailableError,
)

OURS = [
    ipaddress.ip_network(network)
    for network in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
] + [ipaddress.ip_network(network) for network in ("::1/128", "fc00::/7")]


def _is_ours(address: str) -> bool:
    found = ipaddress.ip_address(address)
    return any(found in network for network in OURS if network.version == found.version)


class OpenAICompatibleProvider:
    def __init__(self, voices: tuple[str, ...]) -> None:
        """Takes the voices in our settings, because a server may quietly replace an unknown one."""
        self._voices = voices

    @property
    def _address(self) -> SplitResult:
        return urlsplit(os.environ.get("SPEECH_ADDRESS", ""))

    @property
    def _model(self) -> str:
        return os.environ.get("SPEECH_MODEL", "")

    def _find(self) -> str | None:
        """The server's number on our network, or None if any of its numbers is elsewhere."""
        address = self._address
        if address.scheme != "http" or not address.hostname:
            return None
        try:
            port = address.port or 80
            rows = socket.getaddrinfo(address.hostname, port, type=socket.SOCK_STREAM)
        except (OSError, ValueError):
            raise UnavailableError("The speech server's name was not found.") from None
        numbers = [str(row[4][0]) for row in rows]
        return numbers[0] if all(_is_ours(number) for number in numbers) else None

    @cached_property
    def _commercial(self) -> bool:
        return self._find() is None

    def capabilities(self) -> Capabilities:
        if not self._model:
            raise NotAllowedError("SPEECH_MODEL is not set.")
        return Capabilities(
            provider="openai_compatible",
            model_version=self._model,
            commercial=self._commercial,
            max_characters=4096,
            word_timings=False,
            voices=self._voices,
        )

    def synthesize(self, request: SpeechRequest) -> SpeechResult:
        if request.voice not in self._voices:
            raise RejectedError("Unknown voice")
        # Looked up each time, and used as a number, so a name cannot start to point elsewhere.
        number = self._find()
        if number is None:
            raise NotAllowedError("The speech server is not on our own network.")
        body = {
            "model": self._model,
            "input": request.spoken_text,
            "voice": request.voice,
            "response_format": "wav",
            "speed": 1.0,
        }
        try:
            status, data = self._send(number, json.dumps(body).encode(), request.deadline_ms)
        except (OSError, http.client.HTTPException) as error:
            why = type(error).__name__
            raise UnavailableError(f"The speech server did not answer: {why}") from None
        if status in (400, 413, 422):
            raise RejectedError(f"The speech server refused the line: {status}")
        if status != 200:
            raise UnavailableError(f"The speech server answered {status}")
        if not data.startswith(b"RIFF"):
            raise BadOutputError("The speech server did not send a WAV file.")
        return SpeechResult(audio.from_any_wav(data), None)

    def _send(self, number: str, body: bytes, deadline_ms: int) -> tuple[int, bytes]:
        address = self._address
        seconds = deadline_ms / 1000
        ends = time.monotonic() + seconds
        connection = http.client.HTTPConnection(number, address.port or 80, timeout=seconds)
        connection.connect()
        # The timeout above is for each read. This ends a slow answer that never stops arriving.
        line = connection.sock.dup()
        end = threading.Timer(seconds, _hang_up, [line])
        end.start()
        try:
            path = address.path.rstrip("/") + "/v1/audio/speech"
            headers = {"Host": address.netloc.rpartition("@")[2]}
            headers["Content-Type"] = "application/json"
            connection.request("POST", path, body, headers)
            with connection.getresponse() as answer:
                data = answer.read()
                if time.monotonic() >= ends:
                    raise TimeoutError
                return answer.status, data
        finally:
            end.cancel()
            connection.close()
            line.close()


def _hang_up(line: socket.socket) -> None:
    with contextlib.suppress(OSError):
        line.shutdown(socket.SHUT_RDWR)
