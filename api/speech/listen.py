"""Compares what a line should say with what a transcriber heard (ES-03 section 10).

A transcriber makes small mistakes too. So only a difference that could mislead somebody is
serious: a number, a "not", a word that is missing, or a word that became quite another one.
"""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

from api.speech import say as rules

NEGATIVES = frozenset(
    "not no never none nor neither nobody nothing without unless except cannot".split()
)
ORDINALS = {rules.ordinal(n): rules.number(n) for n in [*range(1, 20), *range(20, 100, 10)]}
NUMBERS = frozenset(
    [*rules.ONES, *rules.TENS, "hundred", *rules.SCALES, "point", "percent", "dollars", "cents"]
)
# A transcriber often leaves these out or swaps them, and the meaning stays.
LIGHT = frozenset(
    "a an the and of to in on at by for from as is are was were be it its that this than or so"
    " with has have had will would do does did we our i you your they their he she".split()
)
EVERY = 20  # One line in this many is checked, besides those that matter most
UNLIKE = 0.5  # Below this, two words do not sound like each other


@dataclass(frozen=True)
class Heard:
    serious: tuple[str, ...]
    small: tuple[str, ...]


def _words(text: str, pronunciations: dict[str, str]) -> list[str]:
    """Plain words in one form, so that "$1.2M" and "one point two million dollars" are equal."""
    text = re.sub(r"\bper cent\b", "percent", text.replace("’", "'"))
    text = re.sub(r"(?<=\w)(?=\$)", " ", text)
    # "$3 billion U.S. dollars" names the currency twice.
    text = re.sub(r"\$([\d.,]+(?: \w+)?)(?= U\.?S\.? dollars)", r"\1", text)
    said: list[str] = []
    parts = text.split()
    for index in range(len(parts)):
        try:
            # With its neighbours, because "billion" and "December" change how a number is said.
            around = tuple(parts[max(0, index - 1) : index + 2])
            spoken = rules.say(around, pronunciations)
            place = min(index, 1)
            begin = sum(spoken.counts[:place])
            said += spoken.text.split()[begin : begin + spoken.counts[place]]
        except rules.CannotSayError:
            said += re.sub(r"(\d+)", lambda n: f" {rules.number(int(n[1]))} ", parts[index]).split()
    words: list[str] = []
    for word in " ".join(said).replace("-", " ").lower().split():
        word = re.sub(r"^can't$|^cannot$", "can not", re.sub(r"[^a-z']", "", word).strip("'"))
        word = re.sub(r"^won't$", "will not", word)
        word = re.sub(r"n't$", " not", word)
        for one in word.split():
            one = one.removesuffix("'s") if one.endswith("'s") else one.replace("'", "")
            one = ORDINALS.get(one, one)
            words.append({"dollar": "dollars", "cent": "cents", "oh": "zero"}.get(one, one))
    # "and" comes and goes inside numbers, and nothing depends on it.
    return [word for word in words if word and word != "and"]


def should_check(spoken: str) -> bool:
    """Every line with a number or a "not", and 5% of the others. The same line, always the same."""
    if any(word in NUMBERS or word in NEGATIVES for word in _words(spoken, {})):
        return True
    return int(hashlib.sha256(spoken.encode()).hexdigest(), 16) % EVERY == 0


def compare(spoken: str, heard: str, pronunciations: dict[str, str]) -> Heard:
    wanted, found = _words(spoken, pronunciations), _words(heard, pronunciations)
    serious: list[str] = []
    small: list[str] = []
    for kind, a, b, c, d in SequenceMatcher(None, wanted, found, autojunk=False).get_opcodes():
        ours, theirs = wanted[a:b], found[c:d]
        # "C I C D" and "CICD", or "pitch books" and "pitchbooks"
        if kind == "equal" or "".join(ours) == "".join(theirs):
            continue
        what = f"{' '.join(ours) or '(nothing)'} -> {' '.join(theirs) or '(nothing)'}"
        (serious if _is_serious(ours, theirs) else small).append(what)
    return Heard(tuple(serious), tuple(small))


def _is_serious(ours: list[str], theirs: list[str]) -> bool:
    if not ours and set(theirs) == {"dollars"}:
        return False  # It writes "$2.7 billion" even where a host leaves out "dollars".
    for kind in (NEGATIVES, NUMBERS):
        if Counter(w for w in ours if w in kind) != Counter(w for w in theirs if w in kind):
            return True
    left = [word for word in ours if word not in LIGHT]
    if not left:
        return False
    heard = "".join(theirs)
    # Each word needs something like it on the other side, or else it was dropped or replaced.
    alike = SequenceMatcher(None, "".join(ours), heard, autojunk=False).ratio()
    return alike < UNLIKE or len(heard) < len("".join(left)) * UNLIKE
