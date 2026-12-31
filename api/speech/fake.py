"""Tones in place of a voice, with exact times. For tests, and for runs without the voice files."""

import array
import math

from api.speech.contract import (
    SAMPLE_RATE,
    Capabilities,
    RejectedError,
    SpeechRequest,
    SpeechResult,
    SpokenWord,
)

WORD_MS, GAP_MS = 220, 60
VOICES = {"low": 180, "high": 260, "middle": 220, "deep": 140}


class FakeProvider:
    def capabilities(self) -> Capabilities:
        return Capabilities("fake", "1", False, 100_000, True, tuple(VOICES))

    def synthesize(self, request: SpeechRequest) -> SpeechResult:
        if request.voice not in VOICES:
            raise RejectedError("Unknown voice")
        pitch = VOICES[request.voice]
        tone = array.array(
            "h",
            (
                int(6000 * math.sin(2 * math.pi * pitch * n / SAMPLE_RATE))
                for n in range(SAMPLE_RATE * WORD_MS // 1000)
            ),
        ).tobytes()
        gap = bytes(2 * (SAMPLE_RATE * GAP_MS // 1000))
        count = len(request.spoken_text.split())
        words = tuple(
            SpokenWord(n * (WORD_MS + GAP_MS), n * (WORD_MS + GAP_MS) + WORD_MS)
            for n in range(count)
        )
        return SpeechResult((tone + gap) * count, words)
