"""Checks a line before it is spoken: in code, then by a second model call (ES-05 sections 5, 6).

The script and the live answers use the same checks. IDs are short names that the caller chose.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

Code = Literal[
    "no_source",
    "number",
    "name",
    "address",
    "condition",
    "cannot_say",
    "support",
    "states_fact",
]


@dataclass(frozen=True)
class Condition:
    text: str
    must_keep: bool  # it belongs to a must-keep claim, so it is always said


@dataclass(frozen=True)
class Source:
    """What a sentence may cite: a claim in a script, or a passage in an answer."""

    passage: str
    document: str  # its name
    quote: str = ""
    pdf_table: bool = False
    must_keep: bool = False
    conditions: tuple[Condition, ...] = ()


@dataclass(frozen=True)
class Sentence:
    text: str
    cites: tuple[str, ...] = ()  # none: it only connects, and holds no fact


@dataclass(frozen=True)
class Problem:
    """A warning has the same form, with the code "table", "not_needed" or "negative"."""

    sentence: int  # counted from 0
    code: str
    detail: str


@dataclass(frozen=True)
class Checked:
    problems: tuple[Problem, ...] = ()
    warnings: tuple[Problem, ...] = ()


@dataclass(frozen=True)
class Settled:
    result: Literal["passed", "cut", "needs_you"]
    line: tuple[Sentence, ...]
    checked: Checked
    suggestion: tuple[Sentence, ...] | None = None  # a shorter line that passes, if there is one


def names_in(texts: Sequence[str]) -> frozenset[str]:
    """Words with a capital in mid-sentence. Give it all the text of the documents, once."""
    raise NotImplementedError


def check_in_code(
    line: Sequence[Sentence],
    sources: Mapping[str, Source],
    names: frozenset[str],
    pronunciations: Mapping[str, str],
) -> list[Problem]:
    raise NotImplementedError


def check_line(
    line: Sequence[Sentence],
    sources: Mapping[str, Source],
    names: frozenset[str],
    pronunciations: Mapping[str, str],
    seconds: float = 600,
) -> Checked:
    """Every check. The model is asked only about a line that passes the checks in code."""
    raise NotImplementedError


def repair(
    line: Sequence[Sentence],
    problems: Sequence[Problem],
    sources: Mapping[str, Source],
    seconds: float = 600,
) -> tuple[Sentence, ...]:
    """Asks the model once for a better line. The result is not checked yet."""
    raise NotImplementedError


def settle(
    line: Sequence[Sentence],
    sources: Mapping[str, Source],
    names: frozenset[str],
    pronunciations: Mapping[str, str],
    stated_elsewhere: frozenset[str] = frozenset(),
) -> Settled:
    """Checks, repairs once, checks again, and then keeps the line, cuts it or asks a person.

    `stated_elsewhere` holds the must-keep claims that another line states. A model that does not
    answer raises its error, and nothing is cut.
    """
    raise NotImplementedError
