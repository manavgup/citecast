"""The Kokoro voices, run on this machine with no network (decision D28).

The model works out a length for every sound. tools/get_voices.py adds that as an output, so the
word times come from the model itself and no separate aligner is needed.
"""

# These libraries have no types.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportMissingTypeStubs=false

import json
import logging
import os
from functools import cached_property
from pathlib import Path
from typing import Any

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

MODEL, VOICES = "kokoro-v1.0-lengths.onnx", "voices-v1.0.bin"
FRAME_MS = 25
# Measured in proof A: the model's lengths run this far behind the sound.
LATE_MS = 75
LONGEST = 500  # sounds in one call; the model's limit is 510
UNKNOWN = "❓"

log = logging.getLogger(__name__)


class KokoroProvider:
    """Loads its files on first use, so a process that makes no audio stays small."""

    def __init__(self, folder: Path | None = None) -> None:
        self._folder = folder or Path(os.environ.get("SPEECH_FILES", "speech-files"))

    @cached_property
    def _model(self) -> Any:
        try:
            import onnxruntime

            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = int(os.environ.get("SPEECH_THREADS", "2"))
            return onnxruntime.InferenceSession(
                str(self._folder / MODEL), options, providers=["CPUExecutionProvider"]
            )
        except Exception as error:
            raise UnavailableError(
                f"The voice model did not load: {type(error).__name__}"
            ) from None

    @cached_property
    def _styles(self) -> Any:
        try:
            import numpy

            return numpy.load(self._folder / VOICES)
        except Exception as error:
            raise UnavailableError(f"The voices did not load: {type(error).__name__}") from None

    @cached_property
    def _reader(self) -> Any:
        try:
            from misaki import en

            return en.G2P(trf=False, british=False, fallback=None, unk=UNKNOWN)
        except Exception as error:
            raise UnavailableError(f"The reader did not load: {type(error).__name__}") from None

    @cached_property
    def _ids(self) -> dict[str, int]:
        file = Path(__file__).with_name("kokoro_sounds.json")
        return json.loads(file.read_text(encoding="utf-8"))

    def capabilities(self) -> Capabilities:
        return Capabilities("kokoro", "1.0+misaki-0.9.4", False, 2000, True, tuple(self._styles))

    def _sounds(self, text: str) -> list[str]:
        """The sounds of each word. Fails on an unknown word, because a guess could be wrong."""
        words = [""]
        unknown: list[str] = []
        _, tokens = self._reader(text)
        for token in tokens:
            sounds = token.phonemes
            if sounds is None or UNKNOWN in sounds:
                unknown.append(token.text)
                continue
            words[-1] += "".join(sound for sound in sounds if sound in self._ids)
            if token.whitespace:
                words.append("")
        if unknown:
            raise RejectedError("A word has no pronunciation.", tuple(unknown))
        words = words if words[-1] else words[:-1]
        if len(words) != len(text.split()) or not all(words):
            raise BadOutputError("The reader joined or dropped a word.")
        return words

    def synthesize(self, request: SpeechRequest) -> SpeechResult:
        import numpy

        if request.voice not in self._styles:
            raise RejectedError("Unknown voice")
        words = self._sounds(request.spoken_text)
        audio: list[Any] = []
        times: list[SpokenWord] = []
        begin = 0
        while begin < len(words):
            end = self._stop(words, begin)
            offset = sum(len(part) for part in audio) * 1000 // SAMPLE_RATE
            sound, found = self._speak(words[begin:end], self._styles[request.voice])
            audio.append(sound)
            times += [SpokenWord(offset + a, offset + b) for a, b in found]
            begin = end
        whole = numpy.concatenate(audio)
        samples = (numpy.clip(whole, -1, 1) * 32767).astype("<i2").tobytes()
        return SpeechResult(samples, tuple(times))

    @staticmethod
    def _stop(words: list[str], begin: int) -> int:
        """As many words as fit in one call, stopping at the end of a sentence if it can."""
        size, best = 0, begin
        for end in range(begin, len(words)):
            size += len(words[end]) + 1
            if size > LONGEST:
                return best if best > begin else max(end, begin + 1)
            if words[end][-1] in ".!?":
                best = end + 1
        return len(words)

    def _speak(self, words: list[str], style: Any) -> tuple[Any, list[tuple[int, int]]]:
        import numpy

        line = " ".join(words)
        ids = [self._ids[sound] for sound in line]
        audio, lengths = self._model.run(
            None,
            {
                "tokens": [[0, *ids, 0]],
                "style": numpy.asarray(style[len(ids)], dtype="float32").reshape(1, -1),
                "speed": numpy.array([1.0], dtype="float32"),
            },
        )
        audio = audio.squeeze()
        # One length for each sound, and one for the pause at each end.
        starts = numpy.concatenate([[0], numpy.cumsum(lengths.squeeze())]) * FRAME_MS - LATE_MS
        if len(starts) != len(ids) + 3:
            raise BadOutputError("The model did not give a length for each sound.")
        last = len(audio) * 1000 // SAMPLE_RATE
        times: list[tuple[int, int]] = []
        place = 1
        for word in words:
            start, end = starts[place], starts[place + len(word)]
            times.append((int(numpy.clip(start, 0, last)), int(numpy.clip(end, 0, last))))
            place += len(word) + 1
        return audio, times
