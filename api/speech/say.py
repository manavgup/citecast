"""Turns script words into the words an engine says (ES-03 section 5).

Each script word becomes one or more spoken words, so every script word keeps its own time.
"""

import re
from dataclasses import dataclass

# Part of the key that finds stored audio. Change it whenever this file changes what is said.
VERSION = "5"

ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
TENS = ["zero", "ten", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
SCALES = ("thousand", "million", "billion", "trillion")
UNITS = {"%": "percent", "$": "dollars"}
NUMBER = re.compile(r"([$]?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(%?)")
ORDINAL = re.compile(r"(\d{1,3})(?:st|nd|rd|th)")
QUARTER = re.compile(r"(Q|H|FY)([1-9]\d{0,3})")
YEAR = re.compile(r"(?:19|20)\d\d")
# "Tier II" would be read "Tier I I". "I" alone is a word, except after one of these.
ROMAN = re.compile(r"[IVX]{2,}(?:[-–—].*)?")
ONE_ROMAN = re.compile(r"[IVX](?:[-–—].*)?")
SHORT_MONTHS = frozenset("Jan Feb Mar Apr Jun Jul Aug Sep Sept Oct Nov Dec".split())
SHORT_SCALES = frozenset(["k", "m", "mm", "mn", "b", "bn", "t", "tn"])
NUMBERED = frozenset(
    [
        *["Act", "Annex", "Appendix", "Article", "Basel", "Category", "Chapter", "Class", "Group"],
        *["Level", "Part", "Phase", "Pillar", "Round", "Schedule", "Section", "Stage", "Step"],
        *["Tier", "Title", "Type", "Volume", "War"],
    ]
)
MONTHS = frozenset(
    [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ]
)
# Those that do not just add "th".
IRREGULAR = {
    "one": "first",
    "two": "second",
    "three": "third",
    "five": "fifth",
    "eight": "eighth",
    "nine": "ninth",
    "twelve": "twelfth",
}
OPENING, CLOSING = '"“‘([', '"”’)].,;:!?…'


type Parts = tuple[str, str, str, str]


class CannotSayError(ValueError):
    """The script has something that no rule covers. A person must respell it."""


@dataclass(frozen=True)
class Spoken:
    text: str
    counts: tuple[int, ...]  # how many spoken words each script word became


def number(value: int) -> str:
    if value < 20:
        return ONES[value]
    if value < 100:
        tens, ones = divmod(value, 10)
        return TENS[tens] + (f"-{ONES[ones]}" if ones else "")
    size, name = (1000, "thousand") if value >= 1000 else (100, "hundred")
    for big, scale in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million")):
        if value >= big:
            size, name = big, scale
            break
    high, rest = divmod(value, size)
    joined = " and " if size == 100 else " "
    return f"{number(high)} {name}" + (joined + number(rest) if rest else "")


def ordinal(value: int) -> str:
    words = number(value)
    cut = max(words.rfind(" "), words.rfind("-")) + 1
    last = words[cut:]
    regular = f"{last[:-1]}ieth" if last.endswith("y") else f"{last}th"
    return words[:cut] + IRREGULAR.get(last, regular)


def year(value: int) -> str:
    high, low = divmod(value, 100)
    if low == 0 or 2000 <= value < 2010:
        return number(value)
    return f"{number(high)} {'oh ' if low < 10 else ''}{number(low)}"


def _amount(match: re.Match[str], after: str) -> str:
    money, whole, part, percent = match.groups()
    value = int(whole.replace(",", ""))
    plain_year = not (money or part or percent or "," in whole) and 1900 <= value < 2100
    words = year(value) if plain_year else number(value)
    # Dollars with two decimals and no "billion" after them are dollars and cents.
    dollar = " dollar" if value == 1 else " dollars"
    if money and part and len(part) == 3 and after not in SCALES:
        cents = int(part[1:])
        ending = "cent" if cents == 1 else "cents"
        return words + dollar + (f" and {number(cents)} {ending}" if cents else "")
    if part:
        words += " point " + " ".join(ONES[int(digit)] for digit in part[1:])
    if percent:
        words += " percent"
    # "$72.2 billion" is said "seventy-two point two billion dollars".
    if money and after not in SCALES:
        words += " dollars" if part else dollar
    return words


def _edges(word: str) -> Parts:
    """The whole word, what comes before it, the word itself, and the punctuation after it.

    Without a pattern, because one would be very slow on a long row of exclamation marks.
    """
    rest = word.lstrip(OPENING)
    core = rest.rstrip(CLOSING)
    return word, word[: len(word) - len(rest)], core, rest[len(core) :]


def core(word: str) -> str:
    """The word without the punctuation around it, as a pronunciation is written."""
    return _edges(word)[2]


def say(words: tuple[str, ...], pronunciations: dict[str, str]) -> Spoken:
    """The spoken text, and how many of its words belong to each script word."""
    parts = [_edges(word) for word in words]
    cores = [part[2] for part in parts]
    spoken: list[str] = []
    for index, (part, core) in enumerate(zip(parts, cores, strict=True)):
        after = cores[index + 1] if index + 1 < len(cores) else ""
        before = cores[index - 1] if index else ""
        if core not in pronunciations:
            _refuse_what_is_unclear(words, parts, index)
        # Punctuation shapes the voice, but quotation marks and brackets only confuse it.
        end = "".join(mark for mark in part[3] if mark in ".,;:!?…")
        owner = ""
        if core.endswith(("'s", "’s")) and core[:-2] in pronunciations:
            core, owner = core[:-2], "'s"
        if end.startswith(".") and f"{core}." in pronunciations:
            # The full stop belongs to the short form, so it makes no pause.
            text, end = pronunciations[f"{core}."], end[1:]
        elif core in pronunciations:
            text = pronunciations[core] + owner
        elif match := ORDINAL.fullmatch(core):
            text = ordinal(int(match[1]))
        elif match := QUARTER.fullmatch(core):
            # "Q4" is said "Q four", and "FY2026" is said "F Y twenty twenty-six".
            value = int(match[2])
            said = year(value) if value >= 1900 else number(value)
            text = f"{' '.join(match[1])} {said}"
        elif (
            before in MONTHS
            and not parts[index - 1][3]
            and _is_day(core)
            and after.lower() not in SCALES
        ):
            text = ordinal(int(core))
        elif match := NUMBER.fullmatch(core):
            text = _amount(match, after.lower())
        elif re.search(r"[\d$%&/+=<>~#@*_|\\]", core) or not re.search(r"[^\W_]", core):
            raise CannotSayError(f"No rule says how to read {core!r}")
        else:
            text = core.replace("’", "'").replace("—", " ").replace("–", " ")
        if index and core.lower() in SCALES and _is_money(words[index - 1]):
            text += " dollars"
        spoken.append(text + end)
    counts = tuple(len(text.split()) for text in spoken)
    return Spoken(" ".join(" ".join(spoken).split()), counts)


def _refuse_what_is_unclear(words: tuple[str, ...], parts: list[Parts], index: int) -> None:
    """Some words have more than one reading. A wrong number is worse than a line to rewrite."""
    part, core = parts[index], parts[index][2]
    before = parts[index - 1] if index else None
    after = parts[index + 1][2] if index + 1 < len(parts) else ""
    # "($4 million)"
    closes_after = after.lower() in SCALES and ")" in parts[index + 1][3]
    why = ""
    if NUMBER.fullmatch(core) and re.match(r"\$?0\d", core):
        why = "starts with a zero"
    elif NUMBER.fullmatch(core) and "(" in part[1] and (")" in part[3] or closes_after):
        why = "may be a loss, as brackets mean in accounts"
    elif ROMAN.fullmatch(core) or (
        ONE_ROMAN.fullmatch(core) and before and before[2] in NUMBERED and not before[3]
    ):
        why = "may be a Roman numeral"
    elif before and _is_money(words[index - 1]) and re.match(r"hundred\b", core, re.I):
        why = "is an amount in hundreds"
    elif before and _is_money(words[index - 1]) and "-" in core:
        if core.lower().split("-")[0] in SCALES:
            why = "joins an amount to other words"
    elif before and _is_money(words[index - 1]) and core.lower() in SHORT_SCALES:
        why = "is a short form of an amount"
    elif before and before[2] in SHORT_MONTHS and _is_day(core):
        why = "follows a short month name"
    elif core.lower() in ("dollar", "dollars", "u.s", "us") and _ends_money(words, index):
        # "$3 billion U.S. dollars" would say dollars twice. "$3 billion US" is a kind of dollar.
        why = "follows an amount that is said with dollars already"
    elif core in ("and", "to", "or") and before and _is_money(words[index - 1]):
        # "Between $5 and $10 million" may start at five dollars or at five million.
        last = parts[index + 2][2].lower() if index + 2 < len(parts) else ""
        if not before[3] and _is_money(words[index + 1]) and last in SCALES:
            why = "joins two amounts, and only one of them says how large it is"
    elif before and before[2] in MONTHS and not before[3] and _is_day(core):
        # "March 5." and "March 5, 2026" are dates. "In March 5 people" may not be.
        clear = part[3] or YEAR.fullmatch(after) or after.lower() in SCALES or not after
        why = "" if clear else "may be a day or a number"
    if why:
        raise CannotSayError(f"{core!r} {why}. Write it another way.")


def _ends_money(words: tuple[str, ...], index: int) -> bool:
    if index and _is_money(words[index - 1]):
        return True
    return index > 1 and words[index - 1].lower() in SCALES and _is_money(words[index - 2])


def _is_day(core: str) -> bool:
    return core.isdecimal() and 1 <= int(core) <= 31


def _is_money(word: str) -> bool:
    match = NUMBER.fullmatch(_edges(word)[2])
    return bool(match and match[1])
