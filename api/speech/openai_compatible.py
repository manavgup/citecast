"""Any server with the OpenAI speech endpoint (ES-03 section 3).

The endpoint returns audio only. Word times are spread across the line by the length of each
word, until a local aligner is chosen (M4.5). A server on this machine is not commercial.
"""

import io
import json
import os
import subprocess
import wave
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from api.speech.contract import (
    SAMPLE_RATE,
    BadOutputError,
    Capabilities,
    RejectedError,
    SpeechRequest,
    SpeechResult,
    SpokenWord,
    UnavailableError,
)

# The names OpenAI itself offers. A compatible server may use the same ones.
VOICES = (
    "alloy",
    "ash",
    "ballad",
    "coral",
    "echo",
    "fable",
    "nova",
    "onyx",
    "sage",
    "shimmer",
    "verse",
)
MAX_CHARACTERS = 4096
DEFAULT_ENDPOINT = "http://127.0.0.1:8880/v1"
DEFAULT_MODEL = "tts-1"
LOCAL = frozenset({"127.0.0.1", "localhost", "::1"})


def _local(url: str) -> bool:
    return (urlparse(url).hostname or "") in LOCAL


def _samples(data: bytes) -> bytes:
    """16-bit mono samples at SAMPLE_RATE, converting the file if the server used another format."""
    try:
        with wave.open(io.BytesIO(data)) as file:
            same = (
                file.getnchannels() == 1
                and file.getsampwidth() == 2
                and file.getframerate() == SAMPLE_RATE
            )
            if same:
                frames = file.readframes(file.getnframes())
                if frames:
                    return frames
    except wave.Error:
        pass
    command = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-nostdin",
        "-i",
        "pipe:0",
        "-f",
        "s16le",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "pipe:1",
    ]
    done = subprocess.run(command, input=data, capture_output=True, timeout=60, check=False)  # noqa: S603
    if done.returncode or not done.stdout:
        raise BadOutputError("The server did not return audio that can be played.")
    return done.stdout


def _times(text: str, duration_ms: int) -> tuple[SpokenWord, ...]:
    words = text.split()
    weights = [max(len(word), 1) for word in words]
    total = sum(weights)
    times: list[SpokenWord] = []
    at = 0
    for index, weight in enumerate(weights):
        end = duration_ms if index == len(weights) - 1 else at + duration_ms * weight // total
        times.append(SpokenWord(at, end))
        at = end
    return tuple(times)


class OpenAICompatibleProvider:
    """Reads the server address from SPEECH_ENDPOINT, so a change of server is configuration."""

    def __init__(
        self,
        endpoint: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        self._endpoint = (endpoint or os.environ.get("SPEECH_ENDPOINT", DEFAULT_ENDPOINT)).rstrip(
            "/"
        )
        self._key = os.environ.get("SPEECH_API_KEY", "") if api_key is None else api_key
        self._model = model or os.environ.get("SPEECH_MODEL", DEFAULT_MODEL)

    def capabilities(self) -> Capabilities:
        return Capabilities(
            "openai_compatible",
            self._model,
            not _local(self._endpoint),
            MAX_CHARACTERS,
            VOICES,
        )

    def synthesize(self, request: SpeechRequest) -> SpeechResult:
        if request.voice not in VOICES:
            raise RejectedError("Unknown voice")
        if len(request.spoken_text) > MAX_CHARACTERS:
            raise RejectedError("The text is too long.")
        payload = json.dumps(
            {
                "model": self._model,
                "input": request.spoken_text,
                "voice": request.voice,
                "response_format": "wav",
                "speed": 1.0,
            }
        ).encode()
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        call = Request(  # noqa: S310
            f"{self._endpoint}/audio/speech", data=payload, headers=headers, method="POST"
        )
        try:
            with urlopen(call, timeout=60) as response:  # noqa: S310
                data = response.read()
        except HTTPError as error:
            if error.code >= 500:
                raise UnavailableError("The speech server failed.") from None
            raise RejectedError("The speech server refused the line.") from None
        except (URLError, TimeoutError, OSError):
            raise UnavailableError("The speech server did not answer.") from None
        samples = _samples(data)
        duration_ms = len(samples) // 2 * 1000 // SAMPLE_RATE
        if duration_ms <= 0:
            raise BadOutputError("The audio is empty or silent.")
        return SpeechResult(samples, _times(request.spoken_text, duration_ms))
