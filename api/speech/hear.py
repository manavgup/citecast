"""Turns finished speech back into words, so a line can be checked (ES-03 sections 10 and 11).

The model lives with the other speech files, so a check needs no network.
"""

# faster-whisper has no types.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportMissingTypeStubs=false

import os
from functools import cache
from pathlib import Path
from typing import Any, Protocol

from api.speech.contract import SAMPLE_RATE, UnavailableError

FOLDER = "whisper-base.en"
HEAR_RATE = 16_000


class Transcriber(Protocol):
    def hear(self, samples: bytes) -> str: ...


class Whisper:
    """Local Faster-Whisper. Loads on first use."""

    def __init__(self, folder: Path | None = None) -> None:
        self._folder = folder or Path(os.environ.get("SPEECH_FILES", "speech-files")) / FOLDER

    def hear(self, samples: bytes) -> str:
        if samples[:4] == b"RIFF":
            from api.speech.audio import from_wav

            samples = from_wav(samples)
        try:
            audio = _sixteen(samples)
            segments, _ = self._model.transcribe(
                audio,
                language="en",
                beam_size=5,
                vad_filter=False,
                condition_on_previous_text=False,
            )
            return " ".join(part.text.strip() for part in segments).strip()
        except UnavailableError:
            raise
        except Exception as error:
            raise UnavailableError(f"The transcriber did not run: {type(error).__name__}") from None

    @property
    def _model(self) -> Any:
        return _model(self._folder)


@cache
def _model(folder: Path) -> Any:
    if not (folder / "model.bin").is_file():
        raise UnavailableError("The transcriber files are missing.")
    try:
        from faster_whisper import WhisperModel

        return WhisperModel(str(folder), device="cpu", compute_type="int8")
    except Exception as error:
        raise UnavailableError(f"The transcriber did not load: {type(error).__name__}") from None


def _sixteen(samples: bytes) -> Any:
    import numpy

    pcm = numpy.frombuffer(samples, dtype="<i2").astype("float32") / 32768.0
    if not len(pcm):
        return pcm
    count = max(1, round(len(pcm) * HEAR_RATE / SAMPLE_RATE))
    source = numpy.linspace(0, 1, len(pcm), endpoint=False)
    target = numpy.linspace(0, 1, count, endpoint=False)
    return numpy.interp(target, source, pcm).astype("float32")


@cache
def transcriber() -> Transcriber:
    return Whisper()
