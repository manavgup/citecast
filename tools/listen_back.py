"""Transcribes finished lines and compares them with what they should say (ES-03 section 10).

    uv run --group listen python -m tools.listen_back

It checks every stored line with a number or a "not", and 5% of the others, and fails if one may
have lost or changed its meaning. The transcriber runs on this machine: "make listener" fetches it.
"""

# This library has no types.
# pyright: reportMissingImports=false, reportUnknownVariableType=false
# pyright: reportUnknownMemberType=false

import json
import os
import sys
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy import text

from api.database import engine
from api.speech import audio
from api.speech.contract import SAMPLE_RATE
from api.speech.listen import compare, should_check
from api.speech.settings import settings
from api.storage import store


@cache
def _transcriber() -> Any:
    import sherpa_onnx

    start = str(Path(os.environ.get("SPEECH_FILES", "speech-files")) / "small.en-")
    return sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=f"{start}encoder.int8.onnx",
        decoder=f"{start}decoder.int8.onnx",
        tokens=f"{start}tokens.txt",
        num_threads=2,
    )


def hear(samples: bytes) -> str:
    """The words in a sound. A little silence at each end helps the transcriber."""
    import numpy

    silence = bytes(SAMPLE_RATE * 2 * 3 // 10)
    sound = numpy.frombuffer(silence + samples + silence, dtype="<i2").astype("float32") / 32768
    stream = _transcriber().create_stream()
    stream.accept_waveform(SAMPLE_RATE, sound)
    _transcriber().decode_stream(stream)
    return str(stream.result.text).strip()


def main() -> int:
    # The same words in the same voice are one file, so they are checked once.
    query = """
        select distinct on (cache_key) segment_version_id, spoken_text, timings_ref
        from audio_render where state = 'finished' order by cache_key, created_at
    """
    with engine().connect() as connection:
        lines = connection.execute(text(query)).all()
    chosen = [line for line in lines if should_check(line.spoken_text)]
    wrong = 0
    for line in chosen:
        master = json.loads(store().read(line.timings_ref))["master_ref"]
        heard = hear(audio.from_wav(store().read(master)))
        found = compare(line.spoken_text, heard, settings().pronunciations)
        wrong += bool(found.serious)
        for name, differences in (("WRONG", found.serious), ("small", found.small)):
            if differences:
                print(f"{name}  {line.segment_version_id}  {'; '.join(differences)}")
    print(f"{len(chosen)} of {len(lines)} lines were checked. {wrong} need a person.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
