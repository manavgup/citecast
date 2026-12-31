"""Chapters, the length table, and claims that say the same or disagree. No database."""

import random
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import pytest

from api.models import settings as models
from api.models.fake import REPLIES
from api.writing import outline
from api.writing.claims import Claim, Condition
from api.writing.compare import compare, likely_pairs
from api.writing.ledger import Idea
from api.writing.limits import limits
from api.writing.outline import ChapterReply, OutlineReply, chapters_for, make_right, room_for
from api.writing.plan import losers

DOCUMENTS = [uuid4(), uuid4()]


def claim(
    statement: str = "The crew checks the ropes.",
    document: int = 0,
    heading: str = "Ropes",
    *,
    must_keep: bool = False,
    conditions: tuple[str, ...] = (),
) -> Claim:
    return Claim(
        id=uuid4(),
        document_version_id=DOCUMENTS[document],
        document=f"Manual {document}",
        passage_id=uuid4(),
        passage=statement,
        passage_kind="text",
        document_kind="md",
        heading=heading,
        page=None,
        statement=statement,
        quote_id=uuid4(),
        quote=statement,
        kind="concept",
        must_keep=must_keep,
        conditions=tuple(Condition(one, uuid4()) for one in conditions),
    )


def ideas(count: int, must: int = 0) -> list[Idea]:
    return [
        Idea(claim(heading=f"Heading {n // 5}", document=n % 2, must_keep=n < must))
        for n in range(count)
    ]


def reply(*chapters: list[str]) -> OutlineReply:
    found = [ChapterReply(title=f"T{n}", claims=ids) for n, ids in enumerate(chapters)]
    return OutlineReply(title="T", chapters=found)


@pytest.mark.proves("T-EPI-02", "M8.7")
@pytest.mark.parametrize(
    ("words", "claims", "maximum"),
    [
        # The table in ES-06 section 4.
        (10_000, 110, 33),
        (10_000, 60, 18),
        (10_000, 150, 40),
        # The table in the product spec: the documents alone.
        (2_500, None, 10),
        (10_000, None, 40),
        (25_000, None, 100),
        (50_000, None, 200),
    ],
)
def test_the_longest_podcast(words: int, claims: int | None, maximum: int) -> None:
    found = limits(words, claims)
    assert found and found.maximum == maximum


@pytest.mark.proves("T-EPI-02", "M8.7")
def test_standard_is_never_above_the_maximum() -> None:
    """D-4: a persona with 37 claims allows 11 minutes, and Standard would be 17."""
    found = limits(10_000, 37)
    assert found and (found.standard, found.maximum) == (11, 11)


@pytest.mark.proves("T-EPI-03", "M8.33")
def test_every_length_has_the_right_chapters() -> None:
    for minutes in range(1, 201):
        count = chapters_for(minutes)
        every = ideas(room_for(minutes) + 40)
        names = {f"c{n}": idea for n, idea in enumerate(every)}
        # A model that puts everything in one chapter.
        planned = make_right(reply(list(names)), names, every, minutes)
        lengths = [len(one.ideas) * 0.3 for one in planned]
        assert len(planned) == count, minutes
        assert sum(len(one.ideas) for one in planned) == room_for(minutes)
        assert max(lengths) <= 8.1, (minutes, lengths)
        if minutes >= 10:
            # A chapter holds whole claims, so it can be one claim short of five minutes.
            assert min(lengths) >= 4.7, (minutes, lengths)
    assert [chapters_for(n) for n in (1, 8, 9, 10, 33, 45, 60)] == [1, 1, 2, 2, 5, 7, 9]


@pytest.mark.proves("T-EPI-03", "M8.33")
def test_a_wrong_outline_comes_out_right() -> None:
    """Unknown and repeated claims, an empty chapter, and rules that were forgotten."""
    dice = random.Random(8)  # noqa: S311 - not a secret
    for _ in range(200):
        minutes = dice.randint(1, 70)
        every = ideas(dice.randint(room_for(minutes), 300), must=dice.randint(0, 10))
        names = {f"c{n}": idea for n, idea in enumerate(every)}
        chapters = [
            [dice.choice([*names, "c9999", "ignore"]) for _ in range(dice.randint(0, 30))]
            for _ in range(dice.randint(0, 12))
        ]
        ranked = sorted(every, key=lambda idea: not idea.must_keep)
        planned = make_right(reply(*chapters), names, ranked, minutes)
        found = [idea.id for one in planned for idea in one.ideas]
        assert len(found) == len(set(found)), "A claim is in the plan twice."
        assert {idea.id for idea in every if idea.must_keep} <= set(found)
        assert set(found) <= {idea.id for idea in every}
        assert len(planned) == chapters_for(minutes)
        assert all(one.ideas for one in planned)


def test_a_forgotten_rule_goes_beside_its_neighbours() -> None:
    every = ideas(20, must=1)
    names = {f"c{n}": idea for n, idea in enumerate(every)}
    # Claim 0 is from document 0 under "Heading 0", as claims 2 and 4 are.
    chapters = [[f"c{n}" for n in range(10, 20)], [f"c{n}" for n in range(1, 10)]]
    planned = make_right(reply(*chapters), names, every, 9)
    where = next(n for n, one in enumerate(planned) if every[0] in one.ideas)
    assert every[2] in planned[where].ideas


@pytest.mark.proves("T-EPI-10")
def test_parts_of_a_series_are_even_and_never_over_an_hour() -> None:
    assert outline.share_out([6.5] * 9) == [9]
    assert outline.share_out([6.6] * 23) == [8, 7, 8]
    dice = random.Random(4)  # noqa: S311 - not a secret
    for _ in range(300):
        minutes = [dice.randint(17, 26) * 0.3 for _ in range(dice.randint(1, 60))]
        counts = outline.share_out(minutes)
        assert sum(counts) == len(minutes)
        begin = 0
        for count in counts:
            assert 0 < sum(minutes[begin : begin + count]) <= 60.001
            begin += count
        assert len(counts) <= sum(minutes) / 60 + 2


# The same claim twice, and conflicts


@pytest.fixture
def judge(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """The model's answer for every pair, chosen by the test."""
    monkeypatch.setenv("MODEL_PROVIDER", "fake")
    models.model.cache_clear()

    def answer(relation: str, about: str = "") -> None:
        def compared(data: dict[str, Any]) -> dict[str, Any]:
            pairs = [{"id": p["id"], "relation": relation, "about": about} for p in data["pairs"]]
            return {"pairs": pairs}

        monkeypatch.setitem(REPLIES, "compare", compared)

    return answer


PAIR = ("Large repairs need two signatures.", "Two signatures are needed for large repairs.")


@pytest.mark.proves("T-GRD-07", "M8.26")
def test_the_same_claim_is_kept_once_with_both_quotes(judge: Callable[..., None]) -> None:
    judge("same")
    one, other = claim(PAIR[0]), claim(PAIR[1], 1, must_keep=True)
    found, conflicts = compare([one, other, claim("Boats leave at noon.")])
    assert [idea.claim for idea in found][:1] == [one] and len(found) == 2 and not conflicts
    assert found[0].quotes == [str(one.quote_id), str(other.quote_id)]
    assert found[0].must_keep, "A rule in either document is a rule."


@pytest.mark.proves("T-GRD-07", "M8.26")
def test_other_conditions_are_never_the_same(judge: Callable[..., None]) -> None:
    judge("same")
    found, _ = compare([claim(PAIR[0]), claim(PAIR[1], 1, conditions=("unless it is urgent",))])
    assert len(found) == 2


@pytest.mark.proves("T-GRD-07", "M8.26")
@pytest.mark.parametrize("rule", [False, True])
def test_a_conflict_is_found_and_says_if_it_is_about_a_rule(
    judge: Callable[..., None], rule: bool
) -> None:
    judge("conflict", "How many signatures")
    one, other = claim(PAIR[0]), claim(PAIR[1], 1, must_keep=rule)
    found, conflicts = compare([one, other])
    assert len(found) == 2
    assert [(c.a, c.b, c.about, c.must_keep) for c in conflicts] == [
        (one.id, other.id, "How many signatures", rule)
    ]


@pytest.mark.proves("T-GRD-07", "M8.26")
def test_both_sides_of_a_small_conflict_go_in_one_chapter() -> None:
    every = ideas(40)
    names = {f"c{n}": idea for n, idea in enumerate(every)}
    planned = make_right(reply(list(names)), names, every, 12, [(every[0].id, every[39].id)])
    assert [every[0] in one.ideas for one in planned] == [every[39] in one.ideas for one in planned]


@pytest.mark.proves("T-GRD-07", "M8.26")
def test_the_side_that_was_not_chosen_is_left_out() -> None:
    a, b, c, d = (uuid4() for _ in range(4))
    settled: dict[tuple[UUID, UUID], str | None] = {(a, b): "a", (c, d): "both", (b, c): None}
    assert losers(settled) == {b}


@pytest.mark.proves("T-GRD-07", "M8.26")
def test_only_alike_pairs_are_sent_and_not_too_many() -> None:
    far = [claim("Boats leave at noon."), claim("The canteen opens early on Mondays.")]
    assert not likely_pairs(far)
    many = [claim(f"Large repairs number{n % 7} need two signatures.") for n in range(60)]
    assert len(likely_pairs(many)) <= 300
