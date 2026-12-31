"""What every speech engine must do (ES-03 section 3). Nothing here names an engine."""

from dataclasses import dataclass
from typing import Protocol

SAMPLE_RATE = 24_000


class SpeechError(Exception):
    """The message goes into logs, so it never holds the text of a line."""


class UnavailableError(SpeechError):
    """The engine is down or timed out. Trying again can help."""


class RejectedError(SpeechError):
    """An unknown voice, or text the engine cannot say. Trying again does not help.

    `words` are those that the engine does not know, for a person to see. They are not logged.
    """

    def __init__(self, message: str, words: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.words = words


class BadOutputError(SpeechError):
    """Empty audio, or times that make no sense."""


@dataclass(frozen=True)
class Capabilities:
    provider: str
    model_version: str
    commercial: bool  # true if text leaves our servers to a paid service
    max_characters: int
    voices: tuple[str, ...]


@dataclass(frozen=True)
class SpeechRequest:
    spoken_text: str  # words with one space between them
    voice: str  # the engine's own name for it


@dataclass(frozen=True)
class SpokenWord:
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class SpeechResult:
    samples: bytes  # 16-bit, mono, SAMPLE_RATE
    words: tuple[SpokenWord, ...]  # one for each word of the spoken text


class SpeechProvider(Protocol):
    def capabilities(self) -> Capabilities: ...

    def synthesize(self, request: SpeechRequest) -> SpeechResult: ...


def check(request: SpeechRequest, result: SpeechResult) -> None:
    """Refuses output that would put the highlight in the wrong place."""
    length = len(result.samples) // 2 * 1000 // SAMPLE_RATE
    if not any(result.samples):
        raise BadOutputError("The audio is empty or silent.")
    if len(result.words) != len(request.spoken_text.split()):
        raise BadOutputError("There is not one time for each word.")
    last = 0
    for word in result.words:
        if not last <= word.start_ms <= word.end_ms <= length:
            raise BadOutputError("The word times are not in order, or run past the end.")
        last = word.start_ms
