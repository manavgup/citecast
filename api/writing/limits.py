"""How long a podcast can be (ES-06 section 4). Starting guesses, all in one place."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    """Minutes. `shortest` can be above `maximum`: then the must-keep claims do not fit."""

    usable_words: int
    brief: int
    standard: int
    shortest: int
    maximum: int
    estimated: bool  # the claims have not been read yet
    reason: str  # "words" or "claims": which one sets the maximum


def usable_words(texts: Sequence[str]) -> int:
    """The words of these passages. Text that is repeated counts once."""
    raise NotImplementedError


def limits(words: int, claims: int | None = None, must_keep: int = 0) -> Limits | None:
    """None if there is not enough text for a podcast.

    `claims` counts the different claims that the persona uses, with all must-keep claims.
    """
    raise NotImplementedError


def used_by(persona_kinds: Collection[str], kind: str, must_keep: bool) -> bool:
    """A persona leaves out the kinds it does not rank, unless the claim is must-keep."""
    raise NotImplementedError
