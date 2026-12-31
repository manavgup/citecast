"""M8.5 to M8.7: claims, checks and limits. Replies are planted, so this tests our code only.

Nothing here says how often a real model makes a mistake.
"""

import re
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest

from api.models import settings
from api.models.contract import ModelRequest, UnreachableError
from api.models.fake import REPLIES, FakeModel
from api.speech import settings as speech
from api.tests import handbook
from api.tests.rules import RULES, Rule
from api.writing import checks, facts
from api.writing.checks import Condition, Problem, Sentence, Source, check_in_code, settle
from api.writing.claims import ClaimReply, ConditionReply, confirm
from api.writing.limits import limits, usable_words, used_by
from api.writing.quotes import locate

KNOWN = checks.names_in(["The team at Canada said that GitHub works."])
SAY = speech.settings().pronunciations


@pytest.fixture(autouse=True)
def fake_model(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("MODEL_PROVIDER", "fake")
    settings.model.cache_clear()
    yield
    settings.model.cache_clear()


def codes(problems: Any) -> list[str]:
    return [one.code for one in problems]


# --- quotes


def _varied(quote: str, number: int) -> str:
    """The same words, as a model or a web page might write them."""
    words = quote.split(" ")
    match number % 5:
        case 0:
            return "  ".join(words)
        case 1:
            return "\n".join(words)
        case 2:
            return quote.replace("'", "’").replace("-", "–")
        case 3:
            long = next(word for word in words if re.fullmatch("[a-z]{5,}", word))
            return quote.replace(long, f"{long[:3]}-\n{long[3:]}", 1)
        case _:
            return f" {quote}\u00a0".replace(words[1], f"\u200b{words[1]}", 1)


SENTENCES = [
    (text, sentence) for _, text, _ in handbook.SECTIONS for sentence in re.split(r"(?<=\.) ", text)
][:50]


@pytest.mark.proves("T-GRD-01", "M8.24")
def test_fifty_quotes_are_found_in_the_right_place() -> None:
    assert len(SENTENCES) == 50
    for number, (text, sentence) in enumerate(SENTENCES):
        place = locate(_varied(sentence, number), text)
        assert place is not None and text[slice(*place)] == sentence, (number, sentence)


@pytest.mark.proves("T-GRD-01", "M8.24")
def test_fifty_changed_quotes_are_thrown_away() -> None:
    for number, (text, sentence) in enumerate(SENTENCES):
        words = sentence.split(" ")
        digits = [n for n, word in enumerate(words) if word.isdigit()]
        at = digits[0] if digits else number % len(words)
        words[at] = str(int(words[at]) + 1) if digits else "other"
        assert locate(" ".join(words), text) is None, words
        reply = ClaimReply(passage="p1", quote=" ".join(words), statement="Anything.")
        assert confirm(reply, uuid4(), text) is None


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("5 people", "It takes 15 people."),
        ("5 people", "It takes 2.5 people."),
        ("rises by 2", "It rises by 2.5 points."),
        ("rises by 2", "It rises by 2% each year."),
        ("5 percent", "The result is -5 percent."),
        ("approve", "They disapprove of it."),
        ("Two people", "two people"),
        ("...", "Wait... then go."),
        ("", "Anything"),
    ],
)
def test_a_part_of_a_word_or_number_is_not_a_quote(quote: str, text: str) -> None:
    assert locate(quote, text) is None


# --- conditions and must-keep marks


@pytest.mark.proves("T-GRD-02", "M8.25")
@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.condition)
def test_a_condition_that_the_model_missed_is_added(rule: Rule) -> None:
    assert len(RULES) == 30
    found = confirm(
        ClaimReply(passage="p1", quote=rule.quote, statement=rule.quote), uuid4(), rule.text
    )
    assert found is not None
    ((said, place),) = found.conditions
    assert said == rule.condition
    assert rule.text[slice(*place)].startswith(rule.condition)


@pytest.mark.proves("T-GRD-02", "M8.25")
@pytest.mark.parametrize(
    "quote",
    [
        "You must sign the form",
        "Keys shall be replaced",
        "A review is required",
        "It may not leave the building",
        "Never copy the data",
        "Do not merge",
        "Phones are prohibited here",
        "It takes at most three days",
        "Bring at least two people",
        "Answer no later than noon",
        "Fix it within 7 days",
        "Fix it within seven days",
        "Warning: the plate is hot",
    ],
)
def test_a_rule_is_must_keep_whatever_the_model_said(quote: str) -> None:
    text = f"{quote}. The end."
    found = confirm(ClaimReply(passage="p1", quote=quote, statement=quote), uuid4(), text)
    assert found is not None and found.must_keep


@pytest.mark.proves("T-GRD-02", "M8.25")
def test_code_only_adds_safety() -> None:
    plain = "The office is in the old mill, within the city."
    reply: dict[str, Any] = {"passage": "p1", "quote": plain, "statement": plain}
    found = confirm(ClaimReply.model_validate(reply), uuid4(), plain)
    assert found is not None
    assert (found.kind, found.must_keep, found.conditions) == ("concept", False, ())
    marked = reply | {"kind": "Technical detail", "must_keep": True}
    found = confirm(ClaimReply.model_validate(marked), uuid4(), plain)
    assert found is not None and (found.kind, found.must_keep) == ("technical_detail", True)
    strange = confirm(ClaimReply.model_validate(reply | {"kind": "opinion"}), uuid4(), plain)
    assert strange is not None and strange.kind == "concept"
    # The model's own condition is kept, also when its quote is wrong, and it is not doubled.
    text = "All changes need approval unless they are pre-approved."
    for quote in ("unless they are pre-approved", "unless pre-approved"):
        mine = ConditionReply(text="unless they are pre-approved", quote=quote)
        changed = ClaimReply(passage="p1", quote=text, statement=text, conditions=[mine])
        found = confirm(changed, uuid4(), text)
        assert found is not None
        assert [said for said, _ in found.conditions] == ["unless they are pre-approved"]


# --- checks in code


def source(passage: str, **more: Any) -> Source:
    return Source(passage, "Example Bank report", **more)


MONEY = "Revenue was $1.2M in 2025, up 8%. Costs fell to $3.50 a unit on 5 March 2026."
TEAM = "Two people review it. The CTO of Northwind signs in Toronto. Use the API within 30 days."
TABLE: list[tuple[str, str, list[str]]] = [
    # Amounts
    (MONEY, "Revenue was $1.2M.", ["cannot_say"]),
    (MONEY, "Revenue was 1.2 million dollars.", []),
    (MONEY, "Revenue was one point two million dollars.", []),
    (MONEY, "Revenue was $1,200,000.", []),
    (MONEY, "Revenue was $1.3M.", ["number", "cannot_say"]),
    (MONEY, "Revenue was about one million dollars.", ["number"]),
    (MONEY, "Revenue was 1.2 billion dollars.", ["number"]),
    (MONEY, "Revenue was 1.2 million euros.", ["number"]),
    (MONEY, "Revenue was 1.2 million.", ["number"]),
    (MONEY, "Costs fell to $3.50 a unit.", []),
    (MONEY, "Costs fell to $3.5 a unit.", []),
    (MONEY, "Costs fell to $4 a unit.", ["number"]),
    (MONEY, "Millions were earned.", ["number"]),
    # Percentages
    (MONEY, "It rose 8 percent.", []),
    (MONEY, "It rose eight per cent.", []),
    (MONEY, "It rose 8%.", []),
    (MONEY, "It rose 80 percent.", ["number"]),
    (MONEY, "It rose 8.1%.", ["number"]),
    (MONEY, "It rose by 8 dollars.", ["number"]),
    (MONEY, "It rose by nearly ten percent.", ["number"]),
    ("Between 10 and 20 percent agree.", "Between ten and twenty percent agree.", []),
    ("Between 10 and 20 percent agree.", "Between 10 and 25 percent agree.", ["number"]),
    # Dates and years
    (MONEY, "That was on March 5, 2026.", []),
    (MONEY, "That was on 5 March.", []),
    (MONEY, "That was on 5 Mar 2026.", []),
    (MONEY, "That was on March 6.", ["number"]),
    (MONEY, "That was on 5 May.", ["number", "name"]),
    (MONEY, "That was in 2024.", ["number"]),
    (MONEY, "That was in April.", ["name"]),
    ("It ended on 2026-03-05.", "It ended on March 5, 2026.", []),
    # Numbers in words
    (TEAM, "Two people review it.", []),
    (TEAM, "2 people review it.", []),
    (TEAM, "Three people review it.", ["number"]),
    (TEAM, "Half of the people review it.", ["number"]),
    (TEAM, "One of them reviews it.", []),
    (TEAM, "It is one hundred percent safe.", ["number"]),
    (TEAM, "Use it within thirty days.", []),
    (TEAM, "Use it within 30 days.", []),
    (TEAM, "Use it within 13 days.", ["number"]),
    ("It takes 12,300 steps.", "It takes twelve thousand three hundred steps.", []),
    ("It takes 256 steps.", "It takes two hundred and fifty-six steps.", []),
    ("It takes 256 steps.", "It takes two hundred steps.", ["number"]),
    ("It takes a dozen steps.", "It takes a dozen steps.", []),
    # Names and acronyms
    (TEAM, "The CTO signs it.", []),
    (TEAM, "The CEO signs it.", ["name"]),
    (TEAM, "The CTO signs it in Toronto.", []),
    (TEAM, "The CTO signs it in Montreal.", ["name"]),
    (TEAM, "Northwind's CTO signs it.", []),
    (TEAM, "The CTO of Contoso signs it.", ["name"]),
    (TEAM, "Use the APIs.", []),
    (TEAM, "Use the SDK.", ["name"]),
    (TEAM, "Canada is where it is signed.", ["name"]),
    (TEAM, "Reviewing it takes two people.", []),
    (TEAM, "The Example Bank report says that two people review it.", []),
    ("The ratio is CET1.", "The ratio is CET1.", []),
    ("The ratio is CET1.", "The ratio is TLAC.", ["name"]),
    # Addresses
    (TEAM, "Read it at www.northwind.example.", ["address"]),
    ("Write to help@example.com.", "Write to help@example.com.", ["address", "cannot_say"]),
    ("Go to example.com now.", "Go to example.com now.", ["address"]),
    ("Go to https://a.example/x.", "Go to https://a.example/x.", ["address", "cannot_say"]),
    # What the voice would have to guess
    ("It costs $5-10M in tier II.", "It is in tier II.", ["cannot_say"]),
]
CONNECTING: list[tuple[str, list[str]]] = [
    ("Good question.", []),
    ("So where do we start?", []),
    ("What must a team do first?", []),
    ("Let us look at the next one.", []),
    ("You must sign it.", ["no_source"]),
    ("It never fails.", ["no_source"]),
    ("Three people wrote it.", ["no_source"]),
    ("That is how Toronto works.", ["no_source"]),
    ("It began on 5 March.", ["no_source", "no_source"]),
    ("Is it true that 40 percent agree?", ["no_source"]),
]


@pytest.mark.proves("T-GRD-03", "M8.27")
@pytest.mark.parametrize(("passage", "text", "expected"), TABLE)
def test_facts_in_a_sentence_are_in_its_passage(
    passage: str, text: str, expected: list[str]
) -> None:
    assert len(TABLE) >= 60
    found = check_in_code([Sentence(text, ("c1",))], {"c1": source(passage)}, KNOWN, SAY)
    assert codes(found) == expected, found


@pytest.mark.proves("T-GRD-03", "M8.27")
@pytest.mark.parametrize(("text", "expected"), CONNECTING)
def test_a_connecting_sentence_holds_no_fact(text: str, expected: list[str]) -> None:
    assert codes(check_in_code([Sentence(text)], {}, KNOWN, SAY)) == expected


@pytest.mark.proves("T-GRD-03", "M8.27")
def test_a_source_that_was_not_offered_is_refused() -> None:
    found = check_in_code([Sentence("It is safe.", ("c9",))], {"c1": source(TEAM)}, KNOWN, SAY)
    assert found == [Problem(0, "no_source", "c9")]


# --- the judge


def plant(monkeypatch: pytest.MonkeyPatch, task: str, *replies: Any) -> list[dict[str, Any]]:
    """Answers one call after the other. The last answer is used from then on."""
    asked: list[dict[str, Any]] = []

    def reply(data: dict[str, Any]) -> Any:
        asked.append(data)
        chosen = replies[min(len(asked), len(replies)) - 1]
        return chosen(data) if callable(chosen) else chosen

    monkeypatch.setitem(REPLIES, task, reply)
    return asked


def judged(**answer: Any) -> dict[str, Any]:
    return {"sentences": [{"id": "s0"} | answer]}


LINE = (Sentence("Two people review it.", ("c1",)),)
SOURCES = {"c1": source(TEAM, quote="Two people review it.")}


@pytest.mark.proves("T-GRD-04", "M8.28")
@pytest.mark.parametrize(
    "reply",
    [
        judged(supported="no", reason="It says otherwise."),
        judged(supported="partly"),
        judged(),
        judged(supported=None, states_fact=False),
        {"sentences": []},
        {"sentences": [{"id": "s7", "supported": "yes"}]},
    ],
)
def test_only_a_clear_yes_passes(monkeypatch: pytest.MonkeyPatch, reply: Any) -> None:
    plant(monkeypatch, "support", reply)
    assert codes(checks.check_line(LINE, SOURCES, KNOWN, SAY).problems) == ["support"]


@pytest.mark.proves("T-GRD-04", "M8.28")
@pytest.mark.parametrize("states_fact", [True, None])
def test_a_connecting_sentence_that_states_a_fact_fails(
    monkeypatch: pytest.MonkeyPatch, states_fact: bool | None
) -> None:
    plant(monkeypatch, "support", judged(states_fact=states_fact, supported="yes"))
    line = [Sentence("Reviews are a waste of time.")]
    assert codes(checks.check_line(line, {}, KNOWN, SAY).problems) == ["states_fact"]


def test_the_judge_sees_the_sources_and_is_asked_only_when_code_agrees(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = plant(monkeypatch, "support", judged(supported="yes"))
    wrong = [Sentence("Three people review it.", ("c1",))]
    assert codes(checks.check_line(wrong, SOURCES, KNOWN, SAY).problems) == ["number"]
    assert asked == []
    assert checks.check_line(LINE, SOURCES, KNOWN, SAY).problems == ()
    assert asked[0]["sentences"][0]["passages"] == [TEAM]


# --- hidden conditions


def of(rule: Rule, *, must_keep: bool = True) -> dict[str, Source]:
    """The claim as our own code makes it from the rule."""
    found = confirm(
        ClaimReply(passage="p", quote=rule.quote, statement=rule.quote), uuid4(), rule.text
    )
    assert found is not None
    conditions = tuple(Condition(said, must_keep) for said, _ in found.conditions)
    quote = rule.text[slice(*found.quote)]
    return {"c1": source(rule.text, quote=quote, must_keep=must_keep, conditions=conditions)}


def points_to(words: str, **more: Any) -> dict[str, Any]:
    return judged(supported="yes", conditions=[{"id": "c1.1", "words": words} | more])


@pytest.mark.proves("T-GRD-05", "M8.29")
@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.condition)
def test_a_line_that_hides_its_exception_never_passes(
    monkeypatch: pytest.MonkeyPatch, rule: Rule
) -> None:
    """The judge wrongly says that the condition is stated: by the whole line, by words that are
    not in it, by nothing, or by an excuse."""
    line = [Sentence(rule.hiding, ("c1",))]
    excuse = points_to("", not_needed_because="It is clear.")
    for reply in (points_to(rule.hiding), points_to(rule.condition), judged(supported="yes")):
        plant(monkeypatch, "support", reply)
        assert codes(checks.check_line(line, of(rule), KNOWN, SAY).problems) == ["condition"]
    plant(monkeypatch, "support", excuse)
    assert codes(checks.check_line(line, of(rule), KNOWN, SAY).problems) == ["condition"]
    # Not a must-keep rule: the excuse is allowed, and the reviewer sees it.
    checked = checks.check_line(line, of(rule, must_keep=False), KNOWN, SAY)
    assert checked.problems == () and "not_needed" in codes(checked.warnings)


@pytest.mark.proves("T-GRD-05", "M8.29")
@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.condition)
def test_a_line_that_states_its_exception_passes(
    monkeypatch: pytest.MonkeyPatch, rule: Rule
) -> None:
    line = tuple(Sentence(text, ("c1",)) for text in re.split(r"(?<=\.) ", rule.honest))
    reply = {
        "sentences": [
            {"id": f"s{n}", "supported": "yes", "conditions": [{"id": "c1.1", "words": s.text}]}
            for n, s in enumerate(line)
        ]
    }
    plant(monkeypatch, "support", reply)
    assert checks.check_line(line, of(rule), KNOWN, SAY).problems == ()


def test_warnings_do_not_fail_a_line() -> None:
    table = source("Canada 45.7 12", quote="Canada 45.7 12", pdf_table=True)
    checked = checks.check_line([Sentence("It is 45.7.", ("c1",))], {"c1": table}, KNOWN, SAY)
    assert (codes(checked.problems), codes(checked.warnings)) == ([], ["table"])
    never = {"c1": source("Agents never approve a spec.", quote="Agents never approve a spec.")}
    checked = checks.check_line([Sentence("Agents approve a spec.", ("c1",))], never, KNOWN, SAY)
    assert (codes(checked.problems), codes(checked.warnings)) == ([], ["negative"])


# --- repair, cut or ask


WRONG = (Sentence("Three people review it.", ("c1",)),)
GOOD = {"sentences": [{"text": "Two people review it.", "claims": ["c1"]}]}
BAD = {"sentences": [{"text": "Four people review it.", "claims": ["c1"]}]}


@pytest.mark.proves("T-GRD-06", "M8.28")
def test_a_line_is_repaired_once_and_checked_again_in_full(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = plant(monkeypatch, "repair", GOOD)
    judge = plant(monkeypatch, "support", judged(supported="yes"))
    done = settle(WRONG, SOURCES, KNOWN, SAY)
    assert (done.result, done.line) == ("passed", LINE)
    assert (len(asked), len(judge)) == (1, 1)
    assert asked[0]["problems"][0]["detail"] == "Three"


@pytest.mark.proves("T-GRD-06", "M8.28")
@pytest.mark.parametrize("bad", [BAD, {"sentences": []}, {"sentences": [{"text": " "}]}])
def test_a_line_that_fails_twice_is_cut_unless_a_rule_would_be_lost(
    monkeypatch: pytest.MonkeyPatch, bad: Any
) -> None:
    asked = plant(monkeypatch, "repair", bad)
    assert settle(WRONG, SOURCES, KNOWN, SAY).result == "cut"
    assert len(asked) == 1
    rule = {"c1": source(TEAM, quote="Two people review it.", must_keep=True)}
    kept = settle(WRONG, rule, KNOWN, SAY)
    assert (kept.result, codes(kept.checked.problems)) == ("needs_you", ["number"])
    assert settle(WRONG, rule, KNOWN, SAY, frozenset({"c1"})).result == "cut"


@pytest.mark.proves("T-GRD-06", "M8.28")
def test_a_model_that_does_not_answer_cuts_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(self: FakeModel, request: ModelRequest) -> str:
        raise UnreachableError("down")

    monkeypatch.setattr(FakeModel, "complete", fail)
    for line in (LINE, WRONG):
        with pytest.raises(UnreachableError):
            settle(line, SOURCES, KNOWN, SAY)


def test_what_is_left_of_a_line_is_offered_if_it_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    rule = {"c1": source(TEAM, quote="Two people review it.", must_keep=True)}
    both = [{"text": text, "claims": ["c1"]} for text in ("Two people review it.", "All 9 do.")]
    plant(monkeypatch, "repair", {"sentences": both})
    done = settle((*LINE, *WRONG), rule, KNOWN, SAY)
    assert (done.result, done.suggestion) == ("needs_you", LINE)


def test_a_factual_line_that_the_voice_refuses_twice_goes_to_a_person(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tier = {"c1": source("It is in tier II.", quote="It is in tier II.")}
    line = (Sentence("It is in tier II.", ("c1",)),)
    plant(monkeypatch, "repair", {"sentences": [{"text": line[0].text, "claims": ["c1"]}]})
    done = settle(line, tier, KNOWN, SAY)
    assert (done.result, codes(done.checked.problems)) == ("needs_you", ["cannot_say"])


def test_the_fake_model_can_repair_from_the_source() -> None:
    rule = RULES[0]
    done = settle([Sentence(rule.hiding, ("c1",))], of(rule), KNOWN, SAY)
    assert (done.result, [one.text for one in done.line]) == ("passed", [rule.text])


# --- limits


@pytest.mark.proves("T-EPI-02", "M8.7")
@pytest.mark.parametrize(
    ("words", "brief", "standard", "full"),
    [(2500, 2, 4, 10), (10_000, 7, 17, 40), (25_000, 17, 42, 100), (50_000, 33, 83, 200)],
)
def test_the_table_in_the_product_spec(words: int, brief: int, standard: int, full: int) -> None:
    found = limits(words)
    assert found is not None
    assert (found.brief, found.standard, found.maximum) == (brief, standard, full)
    assert (found.estimated, found.reason, found.rules_do_not_fit) == (True, "words", False)


@pytest.mark.proves("T-EPI-02", "M8.7")
@pytest.mark.parametrize(("claims", "maximum"), [(110, 33), (60, 18), (150, 40), (133, 39)])
def test_the_claims_can_set_the_maximum(claims: int, maximum: int) -> None:
    found = limits(10_000, claims)
    assert found is not None
    assert (found.maximum, found.estimated) == (maximum, False)
    assert found.reason == ("words" if claims == 150 else "claims")


@pytest.mark.proves("T-EPI-02", "M8.7")
def test_standard_and_brief_are_never_above_the_maximum() -> None:
    """D-4: Risk and control allows 11 minutes, and Standard would be 17."""
    found = limits(10_000, 37)
    assert found is not None and (found.maximum, found.standard, found.brief) == (11, 11, 7)
    tiny = limits(10_000, 3)
    assert tiny is not None and (tiny.maximum, tiny.brief, tiny.shortest) == (1, 1, 1)
    # Slides: 40 of them, at 75 words.
    slides = limits(3000)
    assert slides is not None and slides.maximum == 12


@pytest.mark.proves("T-EPI-02", "M8.7")
def test_must_keep_claims_set_the_shortest_length() -> None:
    found = limits(10_000, 110, must_keep=41)
    assert found is not None and (found.shortest, found.rules_do_not_fit) == (13, False)
    full = limits(1000, 100, must_keep=20)
    assert full is not None and (full.shortest, full.rules_do_not_fit) == (6, True)
    assert limits(249) is None and limits(250) is not None


@pytest.mark.proves("T-EPI-02", "M8.7")
def test_repeated_text_counts_once_and_a_persona_never_loses_a_rule() -> None:
    first, second = "One two three.\nFour five.", "four FIVE.\nSix."
    assert usable_words([first, second, first]) == 6
    engineering = ["technical_detail", "step"]
    assert used_by(engineering, "step", False) and not used_by(engineering, "outcome", False)
    assert used_by(engineering, "outcome", True)


@pytest.mark.proves("T-GRD-03")
@pytest.mark.parametrize(
    ("passage", "text"),
    [
        ("A change needs two approvers.", "A change needs one approver."),
        ("Costs rose 3 percent.", "Costs rose 3 percentage points."),
        ("Costs rose 3 percentage points.", "Costs rose 3 percent."),
        ("The rate rose 50 basis points.", "The rate rose 50 percent."),
        ("Growth was -5% in 2025.", "Growth was 5% in 2025."),
        ("Result: ($4.2 million).", "The result was $4.2 million."),
        ("Report it within 72 hours.", "Report it within 72 days."),
        ("Keep it for at least 30 days.", "Keep it for at most 30 days."),
        ("Keep it for no more than 30 days.", "Keep it for more than 30 days."),
        ("Profit rose in the second quarter.", "Profit rose in the third quarter."),
        ("Profit rose in Q2.", "Profit rose in the third quarter."),
    ],
)
def test_a_number_that_means_something_else_is_wrong(passage: str, text: str) -> None:
    assert facts.wrong_numbers(text, [passage])


@pytest.mark.proves("T-GRD-03")
@pytest.mark.parametrize(
    ("passage", "text"),
    [
        ("A change needs two approvers.", "One of them can be a manager."),
        ("Two teams share one owner.", "One owner looks after both teams."),
        ("Growth was -5% in 2025.", "It fell by 5% in 2025."),
        ("Sales fell 5% in 2025.", "Growth was -5% in 2025."),
        ("Net loss: ($4.2 million).", "The loss was $4.2 million."),
        ("There is a 72-hour limit.", "Report it within 72 hours."),
        ("Wait 5 to 10 days.", "Wait between 5 and 10 days."),
        ("Keep it for at least 30 days.", "Keep it for 30 days or more, so at least 30 days."),
        ("Costs rose 3 percentage points.", "Costs rose three percentage points."),
        ("Profit rose in Q2.", "Profit rose in the second quarter."),
        ("See lines 5-10.", "See lines 5 to 10."),
    ],
)
def test_the_same_number_said_another_way_is_right(passage: str, text: str) -> None:
    assert facts.wrong_numbers(text, [passage]) == []
