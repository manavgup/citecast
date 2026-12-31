"""One loudness, one silence at each end, one format (ES-03 section 6)."""

import io
import json
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from api.speech.contract import SAMPLE_RATE, BadOutputError, SpokenWord

# Part of the key that finds stored audio. Change it whenever this file changes the sound.
VERSION = "2"
LOUDNESS, PEAK = -16.0, -1.0
# Encoding makes peaks higher, by up to 2 dB in the sample episodes. So the sound stays below this.
CEILING = -3.5
CLOSE_ENOUGH = 0.3
START_MS, END_MS = 50, 150
QUIET = 0.01  # of full scale


@dataclass(frozen=True)
class Finished:
    samples: bytes
    words: tuple[SpokenWord, ...]

    @property
    def duration_ms(self) -> int:
        return len(self.samples) // 2 * 1000 // SAMPLE_RATE


def _ffmpeg(arguments: list[str], data: bytes) -> tuple[bytes, str]:
    raw = ["-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "pipe:0"]
    command = ["ffmpeg", "-hide_banner", "-nostats", "-y", *raw, *arguments]
    done = subprocess.run(command, input=data, capture_output=True, timeout=60, check=False)  # noqa: S603
    if done.returncode:
        raise BadOutputError("The audio could not be processed.")
    return done.stdout, done.stderr.decode(errors="replace")


def measure(samples: bytes) -> tuple[float, float]:
    """Loudness and true peak."""
    _, log = _ffmpeg(["-af", "loudnorm=print_format=json", "-f", "null", "-"], samples)
    found = json.loads(log[log.rindex("{") : log.rindex("}") + 1])
    return float(found["input_i"]), float(found["input_tp"])


def _array(samples: bytes) -> Any:
    import numpy

    return numpy.frombuffer(samples, dtype="<i2")


def _level(samples: bytes) -> bytes:
    """Brings a line to the set loudness. The limiter takes some away, so it is measured again."""
    loudness, _ = measure(samples)
    # Too short to measure gives minus infinity. Then the level stays as it is.
    if loudness < -70:
        return samples
    gain, done = LOUDNESS - loudness, samples
    limit = f"alimiter=limit={10 ** (CEILING / 20):.4f}:level=false:latency=true"
    for _ in range(4):
        change = ["-af", f"volume={gain:.2f}dB,{limit}", "-f", "s16le", "-ac", "1", "pipe:1"]
        done, _ = _ffmpeg(change, samples)
        missing = LOUDNESS - measure(done)[0]
        if abs(missing) < CLOSE_ENOUGH:
            break
        gain += missing
    return done


def finish(samples: bytes, words: tuple[SpokenWord, ...]) -> Finished:
    import numpy

    loud = numpy.flatnonzero(abs(_array(samples).astype("int32")) > QUIET * 32767)
    if not len(loud):
        raise BadOutputError("The audio is silent.")
    per_ms = SAMPLE_RATE // 1000
    begin = max(0, int(loud[0]) // per_ms - START_MS)
    end = int(loud[-1]) // per_ms + 1
    cut = samples[begin * per_ms * 2 : end * per_ms * 2] + bytes(END_MS * per_ms * 2)
    cut = _level(cut)
    length = len(cut) // 2 // per_ms
    moved = tuple(
        SpokenWord(
            min(max(0, word.start_ms - begin), length), min(max(0, word.end_ms - begin), length)
        )
        for word in words
    )
    return Finished(cut, moved)


def quietest(samples: bytes, begin_ms: int, end_ms: int) -> int:
    """The best place between two sentences to stop or start."""
    import numpy

    step = SAMPLE_RATE // 200  # 5 ms
    part = _array(samples)[begin_ms * SAMPLE_RATE // 1000 : end_ms * SAMPLE_RATE // 1000]
    blocks = len(part) // step
    if blocks < 1:
        return begin_ms
    energy = (part[: blocks * step].astype("float64").reshape(blocks, step) ** 2).mean(axis=1)
    smooth = numpy.convolve(energy, numpy.ones(4) / 4, "same")
    return begin_ms + int(numpy.argmin(smooth)) * 5


def wav(samples: bytes) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(samples)
    return file.getvalue()


def from_wav(data: bytes) -> bytes:
    with wave.open(io.BytesIO(data)) as file:
        return file.readframes(file.getnframes())


def for_player(samples: bytes) -> bytes:
    """AAC in an MP4 file, which every browser in ES-01 plays."""
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "out.m4a"
        options = ["-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", "-map_metadata", "-1"]
        _ffmpeg([*options, "-fflags", "+bitexact", "-flags:a", "+bitexact", str(file)], samples)
        return file.read_bytes()
