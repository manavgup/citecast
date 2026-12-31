"""How long a podcast can be (ES-06 section 4). Starting guesses, all in one place."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Literal

WORDS_FOR_A_MINUTE = 250  # of the documents
SPOKEN_WORDS = 150  # in a minute
BRIEF, STANDARD = 10, 25  # percent of the documents' words that are spoken
FEWEST_WORDS = 250


@dataclass(frozen=True)
class Limits:
    """Whole minutes."""

    usable_words: int
    brief: int
    standard: int
    shortest: int
    maximum: int
    estimated: bool  # the claims have not been read yet
    reason: Literal["words", "claims"]  # what sets the maximum
    rules_do_not_fit: bool  # the must-keep claims need more than the documents allow


def usable_words(texts: Iterable[str]) -> int:
    """The words of these passages. A paragraph that comes back, in any document, counts once."""
    paragraphs = {part.casefold() for text in texts for part in text.split("\n")}
    return sum(len(part.split()) for part in paragraphs)


def limits(words: int, claims: int | None = None, must_keep: int = 0) -> Limits | None:
    """None if there is not enough text for a podcast.

    `claims` counts the different claims that the persona uses, with all must-keep claims. A claim
    takes 0.3 minutes.
    """
    if words < FEWEST_WORDS:
        return None
    by_words = words // WORDS_FOR_A_MINUTE
    by_claims = by_words if claims is None else claims * 3 // 10
    maximum = max(1, min(by_words, by_claims))
    brief = min(maximum, max(1, _minutes(words, BRIEF)))
    needed = (must_keep * 3 + 9) // 10
    return Limits(
        usable_words=words,
        brief=brief,
        standard=min(maximum, max(1, _minutes(words, STANDARD))),
        shortest=max(brief, needed),
        maximum=maximum,
        estimated=claims is None,
        reason="claims" if by_claims < by_words else "words",
        rules_do_not_fit=needed > by_words,
    )


def _minutes(words: int, percent: int) -> int:
    return round(words * percent / 100 / SPOKEN_WORDS)


def used_by(persona_kinds: Collection[str], kind: str, must_keep: bool) -> bool:
    """A persona leaves out the kinds it does not rank, unless the claim is must-keep."""
    return must_keep or kind in persona_kinds
