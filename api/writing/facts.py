"""The numbers, dates and proper names in a sentence, in a form that can be compared.

"$1.2M", "1.2 million dollars" and "one point two million dollars" are the same amount.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal

ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen"
    " fifteen sixteen seventeen eighteen nineteen"
).split()
SMALL = {word: value for value, word in enumerate(ONES)} | {
    word: value * 10
    for value, word in enumerate(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2
    )
}
SCALES = {"thousand": 10**3, "million": 10**6, "billion": 10**9, "trillion": 10**12}
SHORT_SCALES = {
    **dict.fromkeys(["k"], 10**3),
    **dict.fromkeys(["m", "mm", "mn"], 10**6),
    **dict.fromkeys(["b", "bn"], 10**9),
    **dict.fromkeys(["t", "tn"], 10**12),
}
UNITS = {
    **dict.fromkeys(["percent", "percentage"], "%"),
    **dict.fromkeys(["dollar", "dollars"], "$"),
    **dict.fromkeys(["euro", "euros"], "€"),
    **dict.fromkeys(["pound", "pounds"], "£"),
}
MONTHS = (
    "January February March April May June July August September October November December"
).split()
MONTH = {name: number for number, month in enumerate(MONTHS, 1) for name in (month, month[:3])} | {
    "Sept": 9
}
# Amounts that are only words. The same word must be in the source.
LOOSE = frozenset(
    "half twice double triple dozen dozens hundreds thousands millions billions".split()
)
ITEM = re.compile(
    r"""
    (?P<iso>\b\d{4}-\d\d-\d\d\b)
    | (?P<code>[A-Za-z]+\d[\w]*)                       # CET1 and Q4 are names, not numbers
    | (?:(?P<money>(?:US|CA|C|A)?\$|€|£)\s?)?
      (?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)
      (?:(?P<scale>[KkMmBbTt][MmNn]?)(?![A-Za-z]))?(?P<percent>\s?%)?
    | (?P<word>[^\W\d_]+)
    | (?P<end>[.!?;:,()])
    """,
    re.X,
)
# In "$5-10M" and "5 to 10 million dollars", the unit at the end belongs to both numbers.
RANGE = re.compile(
    r"""
    (?P<money>(?:(?:US|CA|C|A)?\$|€|£)?)(?<![\d.,-])(?P<low>\d[\d,]*(?:\.\d+)?)
    (?:\s?[-\u2013]\s?|\s+to\s+)(?:(?:US|CA|C|A)?\$|€|£)?(?P<high>\d[\d,]*(?:\.\d+)?)
    (?P<unit>
      (?:[KkMmBbTt][MmNn]?(?![A-Za-z]))?(?:\s?%)?
      (?:\s(?:thousand|million|billion|trillion)\b)?
      (?:\s(?:percent|per\ cent|dollars?|euros?|pounds?)\b)?
    )
    """,
    re.X,
)
STARTS = re.compile(r"(?:^|[.!?:]\s+|\n)[\"“‘'(\[]*$")


@dataclass(frozen=True)
class Fact:
    """`shown` is how it was written, for the person who reads about the problem."""

    value: str
    shown: str


@dataclass
class _Token:
    word: str = ""
    number: Decimal | None = None
    unit: str = ""
    shown: str = ""


def _both(found: re.Match[str]) -> str:
    money, unit = found["money"], found["unit"]
    if not money and not unit:
        return found[0]
    return f"{money}{found['low']}{unit} to {money}{found['high']}{unit}"


def _tokens(text: str) -> Iterator[_Token]:
    text = RANGE.sub(_both, text)
    for found in ITEM.finditer(text):
        shown = found[0].strip()
        if found["iso"]:
            year, month, day = found["iso"].split("-")
            if 1 <= int(month) <= 12:
                yield _Token(word=MONTHS[int(month) - 1], shown=shown)
            yield _Token(number=Decimal(int(day)), shown=shown)
            yield _Token(word=",", shown="")
            yield _Token(number=Decimal(year), shown=shown)
        elif found["number"]:
            number = Decimal(found["number"].replace(",", ""))
            number *= SHORT_SCALES.get((found["scale"] or "").lower(), 1)
            unit = "%" if found["percent"] else (found["money"] or "")[-1:]
            yield _Token(number=number, unit=unit, shown=shown)
        else:
            yield _Token(word=found["word"] or found["end"] or "", shown=shown)


def _spoken(tokens: list[_Token], at: int) -> tuple[Decimal, int] | None:
    """The number written in words that starts here, and where it ends."""
    total, part, last, start = 0, 0, 1000, at
    while at < len(tokens):
        word = tokens[at].word.lower()
        if word in SMALL and SMALL[word] < last and (last >= 100 or SMALL[word] < 10):
            part += SMALL[word]
            last = SMALL[word] if SMALL[word] >= 20 else 0
        elif word == "hundred" and (0 < part < 100 or at == start):
            part, last = max(part, 1) * 100, 100
        elif word in SCALES and (part or at == start):
            total, part, last = total + max(part, 1) * SCALES[word], 0, 1000
        elif not (word == "and" and at > start and last in (100, 1000) and _small(tokens, at + 1)):
            break
        at += 1
    if at == start:
        return None
    value = Decimal(total + part)
    if at < len(tokens) and tokens[at].word == "point" and _small(tokens, at + 1):
        digits = ""
        at += 1
        while _small(tokens, at) and SMALL[tokens[at].word.lower()] < 10:
            digits += str(SMALL[tokens[at].word.lower()])
            at += 1
        value += Decimal(f"0.{digits or 0}")
        if at < len(tokens) and tokens[at].word in SCALES:
            value *= SCALES[tokens[at].word]
            at += 1
    return value, at


def _small(tokens: list[_Token], at: int) -> bool:
    return at < len(tokens) and tokens[at].word.lower() in SMALL


def numbers(text: str) -> list[Fact]:
    """Every number, amount, percentage and date. "One" alone is a word, as in "this one"."""
    tokens = list(_tokens(text))
    read: list[_Token] = []
    at = 0
    while at < len(tokens):
        token, start = tokens[at], at
        spoken = _spoken(tokens, at) if token.number is None else None
        if spoken:
            value, at = spoken
            token = _Token(number=value, shown=" ".join(t.shown for t in tokens[start:at]))
        else:
            at += 1
        if token.number is not None:
            word = tokens[at].word.lower() if at < len(tokens) else ""
            if word in SCALES or (token.unit and word in SHORT_SCALES):
                token.number *= SCALES.get(word) or SHORT_SCALES[word]
                token.shown += f" {tokens[at].shown}"
                at += 1
            word = tokens[at].word.lower() if at < len(tokens) else ""
            after = tokens[at + 1].word.lower() if at + 1 < len(tokens) else ""
            if not token.unit and (word in UNITS or (word, after) == ("per", "cent")):
                token.unit = UNITS.get(word, "%")
                token.shown += f" {tokens[at].shown}"
                at += 2 if word == "per" else 1
            if spoken and at == start + 1 and tokens[start].word.lower() == "one":
                token = _Token(word="one", shown=token.shown)
        read.append(token)
    return list(_dated(read))


def _dated(tokens: list[_Token]) -> Iterator[Fact]:
    """Joins a day to its month, whichever comes first."""
    skip = -1
    for at, token in enumerate(tokens):
        after = tokens[at + 1] if at + 1 < len(tokens) else _Token()
        if at == skip:
            continue
        if token.word in MONTH and _is_day(after):
            skip = at + 1
            yield Fact(f"{MONTH[token.word]}/{after.number}", f"{token.shown} {after.shown}")
        elif _is_day(token) and after.word in MONTH:
            skip = at + 1
            yield Fact(f"{MONTH[after.word]}/{token.number}", f"{token.shown} {after.shown}")
        elif token.number is not None:
            plain = format(token.number.normalize(), "f")
            yield Fact(f"{plain}{token.unit}", token.shown)
        elif token.word.lower() in LOOSE:
            yield Fact(token.word.lower(), token.shown)


def _is_day(token: _Token) -> bool:
    number = token.number
    return number is not None and not token.unit and number % 1 == 0 and 1 <= number <= 31


def _name(word: str) -> str:
    """One form for "APIs" and "API", and for "Dec" and "December"."""
    if re.fullmatch(r"[A-Z]{2,}s", word):
        return word[:-1]
    return MONTHS[MONTH[word] - 1] if word in MONTH else word


def _capitals(text: str) -> Iterator[tuple[str, bool]]:
    """Words with a capital, and whether they start a sentence."""
    for found in re.finditer(r"[^\W_]+", text):
        word = found[0]
        amount = re.fullmatch(r"\d+[KMBT][MN]?", word)
        if not re.search(r"[A-Z]", word) or word == "I" or amount:
            continue
        strong = len(re.findall(r"[A-Z]", word)) > 1 or bool(re.search(r"\d", word))
        first = STARTS.search(text[max(0, found.start() - 40) : found.start()]) is not None
        yield _name(word), first and not strong


def names(text: str, known: frozenset[str]) -> list[str]:
    """Proper names. The first word of a sentence counts only if it is a known name."""
    return [word for word, first in _capitals(text) if not first or word in known]


def known_names(texts: Iterable[str]) -> frozenset[str]:
    return frozenset(word for text in texts for word, first in _capitals(text) if not first)


def words_of(text: str) -> frozenset[str]:
    """Every word as it is written, to look a name up in."""
    words = {_name(word) for word in re.findall(r"[^\W_]+", text)}
    # "2026-03-05" also names March.
    dates = (fact.value.split("/") for fact in numbers(text) if "/" in fact.value)
    return frozenset(words | {MONTHS[int(month) - 1] for month, _ in dates})
