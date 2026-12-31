"""Finds a quote in the text it is said to come from (ES-05 section 3)."""

import re

MARKS = {
    **dict.fromkeys("“”„‟«»″", '"'),
    **dict.fromkeys("‘’‚‛′", "'"),  # noqa: RUF001
    **dict.fromkeys("‐‑‒–—−", "-"),  # noqa: RUF001
    **{"…": "...", "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"},
    **dict.fromkeys("\u00ad\u200b\u200c\u200d\u2060\ufeff", ""),
}


def locate(quote: str, text: str) -> tuple[int, int] | None:
    """Where the quote is: its first character, and the one after its last. None if it is not there.

    Spaces, line breaks, hyphens at a line end and typographic marks may differ. Nothing else may.
    """
    for mend in (True, False):
        wanted = "".join(_fold(quote.strip(), mend)[0])
        letters, places = _fold(text, mend)
        folded = "".join(letters)
        at = folded.find(wanted) if re.search(r"\w", wanted) else -1
        while at >= 0:
            first, past = places[at], places[at + len(wanted) - 1] + 1
            if _is_whole(text, first, past):
                return first, past
            at = folded.find(wanted, at + 1)
    return None


def _fold(text: str, mend: bool) -> tuple[list[str], list[int]]:
    """The text with plain marks and single spaces, and where each character came from.

    A word split at a line end loses its hyphen with `mend`, and only the space without it.
    """
    letters: list[str] = []
    places: list[int] = []
    for place, letter in enumerate(text):
        if not letter.isspace():
            plain = MARKS.get(letter, letter)
            letters += plain
            places += [place] * len(plain)
        elif letters and letters[-1] != " ":
            split = re.search(r"[a-z]-$", "".join(letters[-2:])) and re.match(
                r"\s+[a-z]", text[place : place + 20]
            )
            if not split:
                letters.append(" ")
                places.append(place)
            elif mend:
                letters.pop()
                places.pop()
    return letters, places


def _is_whole(text: str, first: int, past: int) -> bool:
    """Not a part of a word or of a number: "5 people" is not in "15 people" or "2.5 people"."""
    before, after = text[max(0, first - 2) : first], text[past : past + 2]
    if text[first].isalnum() and re.search(r"\w$", before):
        return False
    if text[past - 1].isalnum() and re.match(r"\w", after):
        return False
    if text[first].isdigit() and re.search(r"(\d[.,]|[$€£\-–−])$", before):  # noqa: RUF001
        return False
    return not (text[past - 1].isdigit() and re.match(r"[.,]\d|%", after))
