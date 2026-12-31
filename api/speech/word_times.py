"""Finds the time of each word when an engine gives none (ES-03 section 4).

Speech stops at commas and full stops, so the pauses in the sound are matched to the punctuation.
Between two pauses, each word gets its share of the sound, by how long it is to say. This is an
estimate: ES-03 section 4 says how far it is from the true times.
"""

import re
from itertools import accumulate, pairwise
from typing import Any

from api.speech.contract import SAMPLE_RATE, BadOutputError, SpeechRequest, SpeechResult, SpokenWord

# Part of the key that finds stored audio. Change it whenever this file changes a time.
VERSION = "1"
STEP_MS = 5
SHORTEST_PAUSE_MS = 60
QUIET = 0.02  # of the loudest part
# What it costs to put a pause after a word with no punctuation, or to find none where one belongs.
UNEXPECTED, MISSED = 0.35, 0.15
SKIPPED = 0.6  # for each 100 ms of a silence that is taken to be inside a word
LAST = 1.25  # how much longer a word is before a pause
STOPS = ".,;:!?…"
# Said quickly, because no weight falls on them.
LIGHT = frozenset(
    "the a an and or of to in is it at as be by on for not we our from that than was if its are"
    " with but can".split()
)


def _size(word: str) -> float:
    """About how many tenths of a second a word takes, fitted to 200 lines of a real voice."""
    letters = re.sub(r"[^A-Za-z]", "", word)
    capitals = letters.removesuffix("s")
    if capitals.isupper() and "-" not in word and letters not in ("A", "I"):
        return 1.8 * len(capitals)  # Spelled out, such as "RBC" or the C in "C I C D"
    low = letters.lower()
    vowels = re.findall(r"[aeiouy]+", re.sub(r"(?<=[^aeiouyl])e(?=s?$)", "", low))
    others = re.sub(r"[aeiouy]", "", low)
    size = 0.7 + 0.8 * max(1, len(vowels)) + 0.35 * len(others)
    return max(0.6, size - 1.0) if low in LIGHT else size


def _pauses(samples: bytes) -> tuple[int, int, list[tuple[int, int]]]:
    """Where the voice starts and stops, and the silences between, in milliseconds."""
    import numpy

    sound = numpy.frombuffer(samples, dtype="<i2").astype("float64")
    block = SAMPLE_RATE * STEP_MS // 1000
    count = len(sound) // block
    level = numpy.sqrt((sound[: count * block].reshape(count, block) ** 2).mean(axis=1))
    voiced: Any = numpy.flatnonzero(level > QUIET * level.max()) if count else []
    if not len(voiced):
        raise BadOutputError("The audio is silent.")
    gaps = [
        (int(a + 1) * STEP_MS, int(b) * STEP_MS)
        for a, b in pairwise(voiced)
        if (b - a - 1) * STEP_MS >= SHORTEST_PAUSE_MS
    ]
    return int(voiced[0]) * STEP_MS, int(voiced[-1] + 1) * STEP_MS, gaps


def _match(words: list[str], sizes: list[float], start: int, stop: int, gaps: Any) -> list[Any]:
    """The cheapest way to put pauses between words: (words before the pause, pause) pairs."""
    before = [0.0, *accumulate(sizes)]
    marks = [0, *accumulate(int(word[-1] in STOPS) for word in words)]
    silent = sum(b - a for a, b in gaps)
    pace = (stop - start - silent) / before[-1]  # milliseconds for each unit of size
    ends = [*gaps, (stop, stop)]
    # best[j][k]: the pause j comes after k words. What it cost, and the pause and words before it.
    best: list[dict[int, tuple[float, int, int]]] = []
    for j, (gap_start, gap_stop) in enumerate(ends):
        last = j == len(ends) - 1
        row: dict[int, tuple[float, int, int]] = {}
        for k in [len(words)] if last else range(1, len(words)):
            here = (
                0.0
                if last or marks[k] > marks[k - 1]
                else UNEXPECTED * (gap_stop - gap_start) / 100
            )
            # Looking back over more than eight pauses costs time and finds nothing better.
            for i in [-1, *range(max(0, j - 8), j)]:
                skipped = sum(b - a for a, b in ends[i + 1 : j]) / 100
                begin = start if i < 0 else ends[i][1]
                sources = {0: (0.0, 0, 0)} if i < 0 else best[i]
                for m, (cost, _, _) in sources.items():
                    if m >= k:
                        continue
                    expected = pace * (before[k] - before[m])
                    wrong = abs(gap_start - begin - expected) / (100 + expected * 0.25)
                    missed = MISSED * (marks[k - 1] - marks[m])
                    total = cost + here + skipped * SKIPPED + wrong**2 + missed
                    if k not in row or total < row[k][0]:
                        row[k] = (total, i, m)
        best.append(row)
    path: list[Any] = []
    j, k = len(ends) - 1, len(words)
    while j >= 0:
        path.append((k, ends[j]))
        _, j, k = best[j][k]
    return path[::-1]


def find(text: str, samples: bytes) -> tuple[SpokenWord, ...]:
    words = text.split()
    sizes = [_size(word) * (LAST if word[-1] in STOPS else 1) for word in words]
    start, stop, gaps = _pauses(samples)
    times: list[SpokenWord] = []
    begin, done = start, 0
    for count, (pause, after) in _match(words, sizes, start, stop, gaps):
        part = sizes[done:count]
        place = float(begin)
        for size in part:
            end = place + (pause - begin) * size / sum(part)
            times.append(SpokenWord(int(place), int(end)))
            place = end
        begin, done = after, count
    return tuple(times)


def with_times(request: SpeechRequest, made: SpeechResult) -> SpeechResult:
    """The same result, with word times if the engine gave none."""
    if made.words is not None:
        return made
    return SpeechResult(made.samples, find(request.spoken_text, made.samples))
