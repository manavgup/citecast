"""Finds claims that say the same, and claims that disagree (ES-05 section 4)."""

import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import batched, combinations
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from api.models.ask import ask
from api.models.contract import BadReplyError
from api.models.fake import REPLIES
from api.writing import prompts
from api.writing.claims import Claim
from api.writing.ledger import Idea

SHARED_WORDS = 3
MOST_PAIRS = 300
AT_ONCE = 30
# Words that many claims share, whatever they are about.
COMMON = frozenset(
    """
    about after also because been before being both does each either every from have into just more
    most must need needs only other over same shall should some such than that their them then there
    these they this those through under until used uses using very were what when where which while
    will with within without would your
    """.split()
)


class Compared(BaseModel):
    id: str
    relation: Literal["same", "conflict", "different"]
    about: str = ""


class CompareReply(BaseModel):
    pairs: list[Compared]


@dataclass(frozen=True)
class Disagreement:
    a: UUID
    b: UUID
    about: str
    must_keep: bool


def content_words(statement: str) -> frozenset[str]:
    words = re.findall(r"[^\W_]+", statement.casefold())
    return frozenset(w for w in words if (len(w) > 3 or w.isdecimal()) and w not in COMMON)


def likely_pairs(claims: Sequence[Claim]) -> list[tuple[Claim, Claim]]:
    """Those that share enough words, the most alike first."""
    words = [content_words(claim.statement) for claim in claims]
    having: defaultdict[str, list[int]] = defaultdict(list)
    for number, found in enumerate(words):
        for word in found:
            having[word].append(number)
    shared = Counter[tuple[int, int]]()
    for numbers in having.values():
        # A word that very many claims share says nothing about any two of them.
        if len(numbers) <= max(20, len(claims) // 5):
            shared.update(combinations(numbers, 2))
    alike = {
        pair: count / len(words[pair[0]] | words[pair[1]])
        for pair, count in shared.items()
        if count >= SHARED_WORDS
    }
    best = sorted(alike, key=lambda pair: (-alike[pair], pair))[:MOST_PAIRS]
    return [(claims[a], claims[b]) for a, b in best]


def _shown(claim: Claim) -> dict[str, object]:
    return {
        "statement": claim.statement,
        "conditions": [condition.text for condition in claim.conditions],
        "document": claim.document,
    }


def _judge(pairs: Sequence[tuple[Claim, Claim]]) -> list[Compared]:
    """One for each pair. A pair that the reply leaves out is asked about once more."""
    found: dict[str, Compared] = {}
    names = {f"p{number}": pair for number, pair in enumerate(pairs, 1)}
    for _ in range(2):
        left = {name: pair for name, pair in names.items() if name not in found}
        if not left:
            break
        data = {"pairs": [{"id": n, "a": _shown(a), "b": _shown(b)} for n, (a, b) in left.items()]}
        reply = ask("compare", prompts.COMPARE, data, CompareReply)
        found |= {one.id: one for one in reply.pairs if one.id in left}
    if len(found) < len(names):
        raise BadReplyError("The model did not compare every pair.")
    return [found[name] for name in names]


def _conditions(claim: Claim) -> frozenset[str]:
    return frozenset(" ".join(one.text.casefold().split()) for one in claim.conditions)


def compare(claims: Sequence[Claim]) -> tuple[list[Idea], list[Disagreement]]:
    pairs = likely_pairs(claims)
    first = {claim.id: claim.id for claim in claims}  # the claim that stands for it

    def standing_for(key: UUID) -> UUID:
        while first[key] != key:
            key = first[key]
        return key

    order = {claim.id: number for number, claim in enumerate(claims)}
    conflicts: list[tuple[Claim, Claim, str]] = []
    for some in batched(pairs, AT_ONCE, strict=False):
        for (a, b), found in zip(some, _judge(some), strict=True):
            if found.relation == "conflict":
                conflicts.append((a, b, found.about.strip()))
            # If the conditions differ, they are not the same, whatever the model says.
            elif found.relation == "same" and _conditions(a) == _conditions(b):
                one, other = sorted((standing_for(a.id), standing_for(b.id)), key=order.__getitem__)
                first[other] = one
    same: defaultdict[UUID, list[Claim]] = defaultdict(list)
    for claim in claims:
        same[standing_for(claim.id)].append(claim)
    ideas = {
        key: Idea(next(c for c in group if c.id == key), tuple(c for c in group if c.id != key))
        for key, group in same.items()
    }
    disagreements: dict[frozenset[UUID], Disagreement] = {}
    for a, b, about in conflicts:
        one, other = ideas[standing_for(a.id)], ideas[standing_for(b.id)]
        if one.id != other.id:
            row = Disagreement(one.id, other.id, about, one.must_keep or other.must_keep)
            disagreements.setdefault(frozenset((one.id, other.id)), row)
    return list(ideas.values()), list(disagreements.values())


def _fake(data: dict[str, Any]) -> dict[str, Any]:
    """The same words are the same claim. The same words with another number are a conflict."""
    pairs: list[dict[str, str]] = []
    for pair in data["pairs"]:
        a, b = (set(content_words(pair[side]["statement"])) for side in ("a", "b"))
        numbers = [{word for word in words if word.isdecimal()} for words in (a, b)]
        relation = "different"
        if a == b:
            relation = "same"
        elif all(numbers) and numbers[0] != numbers[1] and a - numbers[0] == b - numbers[1]:
            relation = "conflict"
        about = "They give different numbers." if relation == "conflict" else ""
        pairs.append({"id": pair["id"], "relation": relation, "about": about})
    return {"pairs": pairs}


REPLIES["compare"] = _fake
