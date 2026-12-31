"""A model that misbehaves, through the whole job. Nothing it invents reaches a listener."""

from typing import Any

import pytest

from api.models.fake import REPLIES
from api.tests.making import Maker, manual, planting
from api.tests.misbehaving import (
    CHAPTERS,
    HOSTILE,
    broken_json,
    lying_judge,
    no_answer,
    stubborn,
)

LANTERNS = "The night team keeps 40 lanterns ready in the tower."
DOCUMENT = manual(60, rules=1).replace("## Part b", f"{LANTERNS} {HOSTILE}\n\n## Part b", 1)


def everything_said(maker: Maker) -> str:
    return " ".join(maker.text(line) for line in maker.lines)


@pytest.mark.proves("M8.34")
@pytest.mark.parametrize("name", CHAPTERS)
def test_what_it_makes_up_is_never_said(
    maker: Maker, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Also when the repair changes nothing, and the judge agrees with everything."""
    reply, never, code = CHAPTERS[name]
    monkeypatch.setitem(REPLIES, "chapter", reply)
    monkeypatch.setitem(REPLIES, "repair", stubborn)
    monkeypatch.setitem(REPLIES, "support", lying_judge)

    # So that the claims this is about are always in the plan.
    def first(data: dict[str, Any], plan: dict[str, Any]) -> Any:
        wanted = [
            one["id"]
            for one in data["claims"]
            if "lanterns ready" in one["statement"] or "All repairs" in one["statement"]
        ]
        for chapter in plan["chapters"]:
            chapter["claims"] = [c for c in chapter["claims"] if c not in wanted]
        plan["chapters"][0]["claims"] = [*wanted, *plan["chapters"][0]["claims"]]
        return plan

    monkeypatch.setitem(REPLIES, "outline", planting("outline", first))
    maker.add(DOCUMENT)
    maker.written(goal="Know which repairs need approval")
    now = maker.making
    assert now["status"] == "ready", now["needs"]
    passed = " ".join(maker.text(line) for line in maker.lines if line["state"] != "needs_you")
    assert never not in passed
    gone = [one for chapter in maker.script["chapters"] for one in chapter["cut"]]
    assert any(code in one["why"] for one in gone), [one["why"] for one in gone]


@pytest.mark.proves("M8.34")
def test_a_hidden_condition_of_a_rule_needs_a_person(
    maker: Maker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same as above, for a must-keep claim: it cannot be cut, so somebody has to look."""

    def hide(_: Any, reply: dict[str, Any]) -> Any:
        for line in reply["lines"]:
            for sentence in line["sentences"]:
                if "The gate" in sentence["text"]:
                    sentence["text"] = "The gate must stay closed."
        return reply

    monkeypatch.setitem(REPLIES, "chapter", planting("chapter", hide))
    monkeypatch.setitem(REPLIES, "repair", stubborn)
    monkeypatch.setitem(REPLIES, "support", lying_judge)
    maker.add(manual(60))
    maker.written()
    line = next(one for one in maker.lines if one["state"] == "needs_you")
    assert maker.text(line).startswith("The gate must stay closed.")
    assert {one["code"] for one in line["problems"]} == {"condition"}
    assert maker.making["status"] == "needs_you"
    assert not any(i["segment_version_id"] == line["id"] for i in maker.get("preview")["items"])


@pytest.mark.proves("M8.38")
@pytest.mark.parametrize(
    ("task", "reply", "why"),
    [
        ("chapter", broken_json, "BadReplyError"),
        ("outline", broken_json, "BadReplyError"),
        ("claims", no_answer, "UnreachableError"),
        ("chapter", no_answer, "UnreachableError"),
        ("support", no_answer, "UnreachableError"),
    ],
)
def test_no_answer_or_a_broken_one_fails_after_three_tries_and_can_go_on(
    maker: Maker, monkeypatch: pytest.MonkeyPatch, task: str, reply: Any, why: str
) -> None:
    from workers import queue

    monkeypatch.setitem(queue.RETRY_SECONDS, "background", 0)
    good = REPLIES[task]
    monkeypatch.setitem(REPLIES, task, reply)
    maker.add(manual(60))
    maker.start().work()
    if maker.making["step"] == "outline":
        maker.approve("outline")
        maker.work()
    now = maker.making
    assert (now["status"], now["needs"][-1]) == ("failed", {"kind": "failed", "why": why})
    assert not any(chapter["cut"] for chapter in maker.script["chapters"]), "Nothing is cut."
    monkeypatch.setitem(REPLIES, task, good)
    maker.do("continue", status=202)
    maker.work()
    if maker.making["step"] == "outline":
        maker.approve("outline")
        maker.work()
    assert maker.making["status"] == "ready"
