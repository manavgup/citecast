"""What every speech engine must do (ES-03 section 3). Nothing here names an engine."""

from dataclasses import dataclass
from typing import Protocol

SAMPLE_RATE = 24_000


class SpeechError(Exception):
    """The message goes into logs, so it never holds the text of a line."""

    retry = False  # The job queue reads this.


class UnavailableError(SpeechError):
    """The engine is down or timed out. Trying again can help."""

    retry = True


class RejectedError(SpeechError):
    """An unknown voice, or text the engine cannot say. Trying again does not help.

    `words` are those that the engine does not know, for a person to see. They are not logged.
    """

    def __init__(self, message: str, words: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.words = words


class NotAllowedError(RejectedError):
    """The engine is commercial, or its settings are not complete."""


class BadOutputError(SpeechError):
    """Empty audio, or times that make no sense. renders.py asks once more before it gives up."""


@dataclass(frozen=True)
class Capabilities:
    provider: str
    model_version: str
    commercial: bool  # true if text leaves our servers to a paid service
    max_characters: int
    word_timings: bool  # false if word_times.py must find them
    voices: tuple[str, ...]


@dataclass(frozen=True)
class SpeechRequest:
    spoken_text: str  # words with one space between them
    voice: str  # the engine's own name for it
    deadline_ms: int = 60_000  # an engine inside this process cannot be stopped partway


@dataclass(frozen=True)
class SpokenWord:
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class SpeechResult:
    samples: bytes  # 16-bit, mono, SAMPLE_RATE
    words: tuple[SpokenWord, ...] | None  # one for each spoken word, or None if not known


class SpeechProvider(Protocol):
    def capabilities(self) -> Capabilities: ...

    def synthesize(self, request: SpeechRequest) -> SpeechResult: ...


def check(request: SpeechRequest, result: SpeechResult) -> tuple[SpokenWord, ...]:
    """The word times. Refuses output that would put the highlight in the wrong place."""
    length = len(result.samples) // 2 * 1000 // SAMPLE_RATE
    if not any(result.samples):
        raise BadOutputError("The audio is empty or silent.")
    if result.words is None or len(result.words) != len(request.spoken_text.split()):
        raise BadOutputError("There is not one time for each word.")
    last = 0
    for word in result.words:
        if not last <= word.start_ms <= word.end_ms <= length:
            raise BadOutputError("The word times are not in order, or run past the end.")
        last = word.start_ms
    return result.words
