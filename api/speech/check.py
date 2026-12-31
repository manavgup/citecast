"""Checks a line: the transcript stays the script, and sampled audio is heard back.

ES-03 section 10. A mismatch in a number, a name or a negative fails the line. Other small
differences are only recorded, because the transcriber makes mistakes too.
"""

import logging
import re
from dataclasses import dataclass

from api.speech.contract import BadOutputError
from api.speech.hear import Transcriber, transcriber
from api.speech.settings import settings

log = logging.getLogger(__name__)

# 5% of bulk lines, chosen from the cache key so the same line is always in or out.
SAMPLE = 20
NUMBER = re.compile(r"\d")
TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?%?|\$?[0-9][0-9,]*(?:\.[0-9]+)?%?")
ALNUM = re.compile(r"[^a-z0-9]+")
NEGATIVE = frozenset(
    [
        "not",
        "never",
        "unless",
        "no",
        "none",
        "nobody",
        "nothing",
        "cannot",
        "neither",
        "nor",
        "without",
    ]
)
ONES = {
    "zero": 0,
    "oh": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
ORDINALS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "eleventh": 11,
    "twelfth": 12,
    "thirteenth": 13,
    "fourteenth": 14,
    "fifteenth": 15,
    "sixteenth": 16,
    "seventeenth": 17,
    "eighteenth": 18,
    "nineteenth": 19,
    "twentieth": 20,
    "thirtieth": 30,
}
SKIP = frozenset(["a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "by", "with"])


@dataclass(frozen=True)
class Report:
    heard: str
    failed: bool
    caught: bool
    reasons: tuple[str, ...]
    notes: tuple[str, ...]


def needs_check(script: str, cache_key: str, must_keep: bool) -> bool:
    """Every line with a number or a must-keep rule, and 5% of the rest."""
    if must_keep or NUMBER.search(script):
        return True
    return int(cache_key[:8], 16) % SAMPLE == 0


def compare(spoken: str, heard: str, script: str) -> Report:
    """Compares what was heard with the spoken text, and names with the script."""
    reasons: list[str] = []
    notes: list[str] = []
    if _numbers(spoken) != _numbers(heard):
        reasons.append("a number changed")
    if _negatives(spoken) != _negatives(heard):
        reasons.append("a negative changed")
    missing_names = [name for name in _names(script) if not _heard_name(heard, name)]
    if missing_names:
        reasons.append("a name changed")
    lost = _missing_words(spoken, heard)
    if lost >= 2:
        reasons.append("words missing")
    elif lost == 1 or _words(spoken) != _words(heard):
        notes.append("small difference")
    failed = any(
        reason in reasons for reason in ("a number changed", "a name changed", "a negative changed")
    ) or ("words missing" in reasons)
    caught = bool(reasons or notes)
    return Report(heard, failed, caught, tuple(reasons), tuple(notes))


def inspect(samples: bytes, spoken: str, script: str, hearer: Transcriber | None = None) -> Report:
    heard = (hearer or transcriber()).hear(samples)
    return compare(spoken, heard, script)


def verify(
    script: str, spoken: str, samples: bytes, cache_key: str, must_keep: bool = False
) -> None:
    """Runs the sampled check. Test tones are not speech, so they are left alone."""
    if settings().provider == "fake" or not needs_check(script, cache_key, must_keep):
        return
    report = inspect(samples, spoken, script)
    if report.notes:
        log.info("Audio check recorded a small difference: %s", ", ".join(report.notes))
    if report.reasons and not report.failed:
        log.warning("Audio check caught a difference: %s", ", ".join(report.reasons))
    if report.failed:
        log.error("Audio check failed the line: %s", ", ".join(report.reasons))
        raise BadOutputError("The audio did not match the spoken text.")
    if report.caught:
        log.warning("Audio check reported a difference.")


def _tokens(text: str) -> list[str]:
    folded = text.casefold().replace("'", "'").replace("'", "'")
    folded = folded.replace("'", "")
    return TOKEN.findall(folded.replace("$", " ").replace(",", ""))


def _words(text: str) -> list[str]:
    return [token for token in _tokens(text) if token not in SKIP]


def _negatives(text: str) -> list[str]:
    found: list[str] = []
    for raw in re.findall(r"[a-z]+(?:'[a-z]+)?", text.casefold().replace("'", "'")):
        word = raw.replace("'", "")
        if (
            word.endswith("nt")
            and word not in {"percent", "point"}
            and (raw.endswith("n't") or word in {"cannot", "cant", "wont"})
        ):
            found.append("not")
        elif word in NEGATIVE:
            found.append(word)
        elif raw.endswith("n't"):
            found.append("not")
    return found


def _numbers(text: str) -> list[str]:
    tokens = _tokens(text)
    found: list[str] = []
    index = 0
    while index < len(tokens):
        value, after = _read_number(tokens, index)
        if value is None:
            index += 1
            continue
        found.append(value)
        index = after
    return found


def _read_number(tokens: list[str], start: int) -> tuple[str | None, int]:
    token = tokens[start]
    digits = token.rstrip("%").lstrip("$").replace(",", "")
    if re.fullmatch(r"\d+(?:\.\d+)?", digits):
        return _plain(digits), start + 1
    if token in ORDINALS:
        return str(ORDINALS[token]), start + 1
    if token not in ONES and token not in TENS:
        return None, start
    # Years such as "twenty twenty-six" and "nineteen oh five".
    if (
        token in set(TENS) | {"nineteen", "twenty"}
        and start + 1 < len(tokens)
        and tokens[start + 1] in ONES | TENS
        and tokens[start + 1] not in SCALES
    ):
        high = TENS.get(token, ONES.get(token, 0))
        low_token = tokens[start + 1]
        low = TENS.get(low_token, ONES.get(low_token, -1))
        after = start + 2
        if low_token in TENS and after < len(tokens) and tokens[after] in ONES:
            low += ONES[tokens[after]]
            after += 1
        if high >= 19 and 0 <= low <= 99 and tokens[start] in {"nineteen", "twenty"}:
            return str(high * 100 + low), after
    value, after = _cardinal(tokens, start)
    if value is None:
        return None, start
    if after < len(tokens) and tokens[after] == "point":
        after += 1
        frac = ""
        while after < len(tokens) and tokens[after] in ONES and ONES[tokens[after]] < 10:
            frac += str(ONES[tokens[after]])
            after += 1
        if frac:
            return _plain(f"{value}.{frac}"), after
    return str(value), after


def _cardinal(tokens: list[str], start: int) -> tuple[int | None, int]:
    total = 0
    current = 0
    index = start
    seen = False
    while index < len(tokens):
        piece = tokens[index]
        if piece in ONES:
            current += ONES[piece]
        elif piece in TENS:
            current += TENS[piece]
        elif piece == "hundred" and seen:
            current = (current or 1) * 100
        elif piece in {"thousand", "million", "billion"} and seen:
            total += (current or 1) * SCALES[piece]
            current = 0
        elif piece in ORDINALS and not seen:
            return ORDINALS[piece], index + 1
        else:
            break
        seen = True
        index += 1
        if index < len(tokens) and tokens[index] == "and" and seen:
            index += 1
    if not seen:
        return None, start
    return total + current, index


def _plain(value: str) -> str:
    if "." in value:
        whole, frac = value.split(".", 1)
        return f"{int(whole)}.{frac.rstrip('0') or '0'}"
    return str(int(value))


def _names(script: str) -> list[str]:
    found: list[str] = []
    for index, raw in enumerate(script.split()):
        core = raw.strip('"“”‘’()[].,;:!?…')
        if not core:
            continue
        letters = [char for char in core if char.isalpha()]
        named = (
            any(char.isdigit() for char in core)
            or (letters and all(char.isupper() for char in letters) and len(letters) > 1)
            or any(char.isupper() for char in core[1:])
            or (index > 0 and core[0].isupper())
        )
        if named:
            found.append(core)
    return found


def _heard_name(heard: str, name: str) -> bool:
    needle = ALNUM.sub("", name.casefold())
    hay = ALNUM.sub("", heard.casefold())
    if not needle:
        return True
    if needle in hay:
        return True
    # Spelled letters, such as "C I C D", become one name in the hearing.
    spelled = ALNUM.sub("", " ".join(name.casefold()))
    if spelled and spelled in hay:
        return True
    return _close(needle, hay)


def _close(needle: str, hay: str) -> bool:
    if len(needle) < 3:
        return needle in hay
    for size in {len(needle) - 1, len(needle), len(needle) + 1}:
        if size < 1:
            continue
        for start in range(0, max(1, len(hay) - size + 1)):
            piece = hay[start : start + size]
            if _distance(needle, piece) <= 1:
                return True
    return False


def _distance(left: str, right: str) -> int:
    if left == right:
        return 0
    if abs(len(left) - len(right)) > 1:
        return 2
    # One insert, delete or change.
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right, strict=True))
    if len(left) > len(right):
        left, right = right, left
    skip = 0
    for index, char in enumerate(left):
        if char != right[index + skip]:
            skip += 1
            if skip > 1 or char != right[index + skip]:
                return 2
    return 1


def _missing_words(spoken: str, heard: str) -> int:
    wanted = [word for word in _words(spoken) if word not in NEGATIVE and not _is_numberish(word)]
    got = set(_words(heard))
    # Digits and spelled numbers are compared as numbers, not as words.
    lost = 0
    for word in wanted:
        if word in got or _is_numberish(word):
            continue
        if any(word in other or other in word for other in got if len(other) > 2):
            continue
        lost += 1
    return lost


def _is_numberish(word: str) -> bool:
    return bool(
        word in ONES
        or word in TENS
        or word in SCALES
        or word in ORDINALS
        or word in {"point", "percent", "dollar", "dollars", "cent", "cents"}
        or re.fullmatch(r"\d+(?:\.\d+)?%?", word)
    )
