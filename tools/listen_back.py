"""Transcribes finished lines and compares them with what they should say (ES-03 section 10).

    uv run --group listen python -m tools.listen_back

It checks every stored line with a number or a "not", and 5% of the others, and fails if one may
have lost or changed its meaning. The transcriber runs on this machine: "make listener" fetches it.
"""

import json
import sys

from sqlalchemy import text

from api.database import engine
from api.speech import audio
from api.speech.contract import SAMPLE_RATE
from api.speech.listen import compare, should_check
from api.speech.settings import settings
from api.speech.whisper import words_in
from api.storage import store


def hear(samples: bytes) -> str:
    return words_in(samples, SAMPLE_RATE)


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
