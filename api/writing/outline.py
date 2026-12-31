"""Chapters: how many, which claims in which, and making the model's outline right (ES-06 5).

Everything here is plain functions, with no database and no model.
"""

import itertools
import math
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from api.models.fake import REPLIES
from api.writing.ledger import Idea, nearest

MINUTES_PER_CLAIM = 0.3  # as in limits.py
SHORTEST_CHAPTER, LONGEST_CHAPTER, USUAL_CHAPTER = 5, 8, 6.5
LONGEST_EPISODE = 60
# The model chooses from more claims than there is room for.
CHOICE = 1.5
FEWEST = math.ceil(SHORTEST_CHAPTER / MINUTES_PER_CLAIM)
MOST = int(LONGEST_CHAPTER / MINUTES_PER_CLAIM)


class ChapterReply(BaseModel):
    title: str
    serves_goal: str = ""
    claims: list[str]


class OutlineReply(BaseModel):
    title: str
    chapters: list[ChapterReply]
    not_supported: list[str] = []


@dataclass(frozen=True)
class Planned:
    title: str
    serves_goal: str
    ideas: tuple[Idea, ...]


def chapters_for(minutes: float) -> int:
    if minutes <= LONGEST_CHAPTER:
        return 1
    return max(math.ceil(minutes / LONGEST_CHAPTER), int(minutes / USUAL_CHAPTER + 0.5))


def room_for(minutes: float) -> int:
    return max(1, int(minutes / MINUTES_PER_CLAIM + 1e-9))


def rank(ideas: Sequence[Idea], kinds: Sequence[str], fit: Mapping[UUID, float]) -> list[Idea]:
    """Must-keep claims, then by kind, then by how well the passage fits the goal."""

    def key(idea: Idea) -> tuple[bool, int, float]:
        kind = idea.claim.kind
        place = kinds.index(kind) if kind in kinds else len(kinds)
        return not idea.must_keep, place, -fit.get(idea.claim.passage_id, 0)

    return sorted((i for i in ideas if i.must_keep or i.claim.kind in kinds), key=key)


def make_right(
    reply: OutlineReply,
    names: Mapping[str, Idea],
    ranked: Sequence[Idea],
    minutes: float,
    together: Collection[tuple[UUID, UUID]] = (),
) -> list[Planned]:
    """Unknown and repeated claims go, missing must-keep claims come in, and chapters are even.

    `ranked` holds every claim that may be used, the best first.
    """
    room, seen = room_for(minutes), set[UUID]()
    found: list[Planned] = []
    for chapter in reply.chapters:
        ideas: list[Idea] = []
        for name in chapter.claims:
            idea = names.get(name)
            if idea and idea.id not in seen:
                seen.add(idea.id)
                ideas.append(idea)
        found.append(Planned(chapter.title.strip(), chapter.serves_goal.strip(), tuple(ideas)))
    found = found or [Planned("", "", ())]
    must = [idea for idea in ranked if idea.must_keep]
    others = [idea for idea in ranked if not idea.must_keep]
    # The length was promised, so there are as many claims as it has room for, if there are enough.
    chosen = [idea for idea in others if idea.id in seen]
    chosen += [idea for idea in others if idea.id not in seen]
    keep = {idea.id for idea in [*must, *chosen[: max(0, room - len(must))]]}
    found = [replace(c, ideas=tuple(i for i in c.ideas if i.id in keep)) for c in found]
    found = [chapter for chapter in found if chapter.ideas] or found[:1]
    for idea in (idea for idea in ranked if idea.id in keep - seen):
        found = put(found, idea)
    found = even_out(found, min(chapters_for(minutes), len(keep) or 1))
    return keep_together(found, together)


def put(chapters: Sequence[Planned], idea: Idea) -> list[Planned]:
    """Beside the claims that come from the same place."""
    place = nearest(idea.claim, [[one.claim for one in chapter.ideas] for chapter in chapters])
    return [
        replace(chapter, ideas=(*chapter.ideas, idea)) if number == place else chapter
        for number, chapter in enumerate(chapters)
    ]


def even_out(chapters: Sequence[Planned], count: int) -> list[Planned]:
    """Exactly `count` chapters, each with 5 to 8 minutes of claims if there are enough.

    The order of the claims stays. Only the places where one chapter ends and the next begins move.
    """
    found = list(chapters)
    while len(found) > count:
        # The two neighbours that are shortest together.
        at = min(range(len(found) - 1), key=lambda n: len(found[n].ideas) + len(found[n + 1].ideas))
        found[at : at + 2] = [replace(found[at], ideas=found[at].ideas + found[at + 1].ideas)]
    while len(found) < count:
        at = max(range(len(found)), key=lambda n: len(found[n].ideas))
        ideas, middle = found[at].ideas, (len(found[at].ideas) + 1) // 2
        rest = replace(found[at], title="", ideas=ideas[middle:])
        found[at : at + 1] = [replace(found[at], ideas=ideas[:middle]), rest]
    every = [idea for chapter in found for idea in chapter.ideas]
    fewest, most = min(FEWEST, len(every) // count), max(MOST, math.ceil(len(every) / count))
    result: list[Planned] = []
    begin = wanted = 0
    for number, chapter in enumerate(found, 1):
        wanted += len(chapter.ideas)
        left = count - number
        low = max(begin + fewest, len(every) - left * most)
        high = min(begin + most, len(every) - left * fewest)
        end = min(max(wanted, low), high)
        result.append(replace(chapter, ideas=tuple(every[begin:end])))
        begin = end
    return result


def keep_together(
    chapters: Sequence[Planned], pairs: Collection[tuple[UUID, UUID]]
) -> list[Planned]:
    """Both sides of a disagreement go in one chapter."""
    found = list(chapters)
    for a, b in pairs:
        where = {idea.id: n for n, chapter in enumerate(found) for idea in chapter.ideas}
        if a not in where or b not in where or where[a] == where[b]:
            continue
        other = next(idea for idea in found[where[b]].ideas if idea.id == b)
        rest = tuple(idea for idea in found[where[b]].ideas if idea.id != b)
        if rest:
            found[where[b]] = replace(found[where[b]], ideas=rest)
            found[where[a]] = replace(found[where[a]], ideas=(*found[where[a]].ideas, other))
    return found


def share_out(minutes: Sequence[float]) -> list[int]:
    """How many chapters each part of a series gets, in order. One number: it is not a series.

    Chapters are not cut, so a podcast of exactly 120 minutes may need a third part.
    """
    parts = max(1, math.ceil(sum(minutes) / LONGEST_EPISODE - 1e-9))
    while True:
        # Each part ends at the chapter that is closest to an even share.
        ends = [0]
        for part in range(1, parts):
            even = sum(minutes) * part / parts
            places = range(ends[-1] + 1, len(minutes) - (parts - part) + 1)
            ends.append(min(places, key=lambda end: abs(sum(minutes[:end]) - even)))
        ends.append(len(minutes))
        sizes = [sum(minutes[a:b]) for a, b in itertools.pairwise(ends)]
        if max(sizes) <= LONGEST_EPISODE + 1e-9 or parts == len(minutes):
            return [b - a for a, b in itertools.pairwise(ends)]
        parts += 1


def _fake(data: dict[str, Any]) -> dict[str, Any]:
    """The rules and the first claims, in reading order, in chapters of the same size."""
    claims, count = data["claims"], data["chapters"]
    must = [one for one in claims if one["must_keep"]]
    others = [one for one in claims if not one["must_keep"]][: max(0, data["room"] - len(must))]
    chosen = [one for one in claims if one in must or one in others]
    size = math.ceil(len(chosen) / count)
    chapters: list[dict[str, Any]] = []
    for number in range(count):
        group = chosen[number * size : (number + 1) * size]
        headings = Counter(one["heading"] for one in group if one["heading"])
        title = headings.most_common(1)[0][0] if headings else f"Chapter {number + 1}"
        ids = [one["id"] for one in group]
        chapters.append({"title": title, "serves_goal": "It covers this part.", "claims": ids})
    return {"title": data["goal"], "chapters": chapters}


REPLIES["outline"] = _fake
