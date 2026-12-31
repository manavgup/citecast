"""Whisper on this machine, through sherpa-onnx. "make listener" fetches its files."""

# This library has no types.
# pyright: reportMissingImports=false, reportUnknownVariableType=false
# pyright: reportUnknownMemberType=false

from functools import cache
from importlib import import_module
from typing import Any

from api.speech.hear import RATE, Heard, whisper_files


@cache
def _recognizer() -> Any:
    # Without stubs, a plain import fails the type check wherever it is installed.
    sherpa_onnx: Any = import_module("sherpa_onnx")
    encoder, decoder, tokens = map(str, whisper_files())
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=encoder, decoder=decoder, tokens=tokens, num_threads=2
    )


def words_in(samples: bytes, rate: int) -> str:
    """The words in a sound. A little silence at each end helps the transcriber."""
    import numpy

    silence = bytes(rate * 2 * 3 // 10)
    sound = numpy.frombuffer(silence + samples + silence, dtype="<i2").astype("float32") / 32768
    stream = _recognizer().create_stream()
    stream.accept_waveform(rate, sound)
    _recognizer().decode_stream(stream)
    return str(stream.result.text).strip()


class Whisper:
    def hear(self, sound: bytes) -> Heard:
        # It does not say how sure it is.
        return Heard(words_in(sound, RATE), None)
