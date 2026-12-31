"""Turns a short recording into text, on our own machine (ES-03 section 11).

Nothing here logs a recording or its text.
"""

import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from itertools import pairwise
from pathlib import Path
from typing import ClassVar, Protocol

from api.speech.contract import RejectedError, UnavailableError

RATE = 16_000
LONGEST_SECONDS = 30  # Whisper hears no more than this at once
LONGEST_BYTES = 5_000_000
READ_SECONDS = 5
QUIET = 150  # of 32,768. Below this, nobody spoke


@dataclass(frozen=True)
class Heard:
    text: str  # empty if there was no speech
    sure: bool | None  # None if the engine cannot tell


class Transcriber(Protocol):
    def hear(self, sound: bytes) -> Heard:
        """`sound` is 16-bit, mono, 16 kHz."""
        ...


class FakeTranscriber:
    """Knows a few tones. The result depends only on the recording."""

    # By pitch, in steps of 200 Hz.
    TONES: ClassVar = {
        2: Heard("How many lanterns does the night team keep ready?", True),
        4: Heard("What does the harbour pilot study?", False),
    }

    def hear(self, sound: bytes) -> Heard:
        samples = memoryview(sound).cast("h")
        middle = samples[len(samples) // 4 : len(samples) * 3 // 4]
        crossings = sum((a < 0) != (b < 0) for a, b in pairwise(middle))
        pitch = crossings / 2 / (len(middle) / RATE)
        return self.TONES.get(round(pitch / 200), Heard("", None))


def _whisper() -> Transcriber:
    from api.speech.whisper import Whisper

    return Whisper()


ADAPTERS: dict[str, Callable[[], Transcriber]] = {"fake": FakeTranscriber, "whisper": _whisper}


def _chosen() -> str:
    name = os.environ.get("TRANSCRIBER", "").strip() or "whisper"
    if name not in (*ADAPTERS, "none"):
        raise ValueError(f"TRANSCRIBER must be none, {' or '.join(ADAPTERS)}.")
    return name


def can_hear() -> bool:
    """False if it is switched off, or its files were not fetched. Typing always works."""
    name = _chosen()
    return name == "fake" or (name == "whisper" and all(one.is_file() for one in whisper_files()))


def whisper_files() -> list[Path]:
    """Fetched by "make listener"."""
    folder = Path(os.environ.get("SPEECH_FILES", "speech-files"))
    names = ("encoder.int8.onnx", "decoder.int8.onnx", "tokens.txt")
    return [folder / f"small.en-{name}" for name in names]


@cache
def transcriber() -> Transcriber:
    if not can_hear():
        raise UnavailableError("No transcriber is set up.")
    return ADAPTERS[_chosen()]()


def read_clip(clip: bytes) -> bytes:
    """What a browser recorded, in the form that a transcriber takes. Never in a file."""
    # Only these formats, so that a crafted file cannot make ffmpeg open another file or address.
    formats = [
        "-protocol_whitelist",
        "pipe",
        "-format_whitelist",
        "matroska,webm,mov,ogg,wav",
    ]
    command = ["ffmpeg", "-v", "error", *formats, "-i", "pipe:0", "-vn"]
    shape = ["-t", str(LONGEST_SECONDS), "-ar", str(RATE), "-ac", "1", "-f", "s16le", "pipe:1"]
    try:
        done = subprocess.run(  # noqa: S603
            [*command, *shape], input=clip, capture_output=True, timeout=READ_SECONDS
        )
    except subprocess.TimeoutExpired:
        raise RejectedError("The recording took too long to read.") from None
    if done.returncode or not done.stdout:
        raise RejectedError("This is not a recording that we can read.")
    return done.stdout


def hear(clip: bytes) -> Heard:
    sound = read_clip(clip)
    samples = memoryview(sound).cast("h")
    # The loudest tenth of a second. A silent recording makes Whisper invent words.
    step = RATE // 10
    parts = [samples[n : n + step] for n in range(0, len(samples), step)]
    if max(sum(map(abs, part)) / len(part) for part in parts) < QUIET:
        return Heard("", None)
    heard = transcriber().hear(sound)
    # "(water running)" and "[BLANK_AUDIO]" are sounds, not words.
    text = " ".join(re.sub(r"\([^)]*\)?|\[[^\]]*\]?|♪", " ", heard.text).split())
    if not re.search(r"\w", text) or text.casefold().strip(".! ") in ("you", "thank you"):
        return Heard("", None)
    return Heard(text, heard.sure)
