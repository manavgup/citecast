"""Reviewing, approving, publishing, versions and withdrawing, through the API (ES-07)."""

import json
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from api.models.fake import REPLIES
from api.review.access import uses, withdraw_uses
from api.speech.contract import SpeechRequest, SpeechResult
from api.speech.fake import FakeProvider
from api.tests.api_client import client
from api.tests.making import Maker, count, manual, planting
from api.tests.misbehaving import stubborn

PRIVATE = "Approved by the person who made it. Not expert-reviewed."


@pytest.fixture
def ready(maker: Maker) -> Maker:
    maker.add(manual(60))
    return maker.written()


@contextmanager
def as_the_app(maker: Maker) -> Generator[Connection]:
    with maker.engine.begin() as connection:
        connection.execute(text("set local role citecast_app"))
        yield connection


def episode_of(maker: Maker) -> str:
    return maker.making["episode_id"]


def share_with(maker: Maker, **people: str) -> Any:
    return maker.http.put(f"/episodes/{episode_of(maker)}/people", json={"people": people})


def as_ben(maker: Maker) -> Maker:
    return Maker(client("ben"), maker.engine, version=maker.version)


def say(line: dict[str, Any], words: str) -> dict[str, Any]:
    """The same sources with other words."""
    cited = [c for s in line["sentences"] for c in s["citations"]]
    return {"sentences": [{"text": words, "citations": cited}]}


def about(maker: Maker, word: str) -> dict[str, Any]:
    return next(one for one in maker.lines if one["factual"] and word in maker.text(one))


# Approvals


@pytest.mark.proves("T-REV-01", "M8.43")
def test_an_approval_counts_only_for_unchanged_content(ready: Maker) -> None:
    ready.approve_lines()
    ready.approve("script")
    assert ready.making["approvals"].keys() == {"outline", "script"}
    changes = {
        "goal": "'Another goal for this podcast'",
        "persona": "'business'",
        "template": "'what_changed'",
        "tone": "'formal'",
        "request": "'Please say more'",
        "wanted_minutes": "3",
        "outline": "jsonb_set(outline, '{chapters,0,title}', '\"Other\"')",
    }
    for column, value in changes.items():
        with ready.engine.connect() as connection:
            before = connection.execute(text(f"select {column} from making")).scalar_one()
        with ready.engine.begin() as owner:
            owner.execute(text(f"update making set {column} = {value}"))
        assert ready.making["approvals"].keys() == {"script"}, column
        with ready.engine.begin() as owner:
            back = json.dumps(before) if column == "outline" else before
            owner.execute(text(f"update making set {column} = :old"), {"old": back})
        assert ready.making["approvals"].keys() == {"outline", "script"}, column
    # Other claims in a chapter, and then another line in the script.
    with ready.engine.begin() as owner:
        owner.execute(
            text("""
                update planned_claim set chapter = null where claim_id = (
                  select claim_id from planned_claim where chapter = 1 limit 1)
            """)
        )
    assert ready.making["approvals"].keys() == {"script"}
    link = next(one for one in ready.lines if not one["factual"] and not one["fixed"])
    ready.do(f"lines/{link['id']}/cut")
    ready.work()
    assert ready.making["approvals"].keys() == set()


@pytest.mark.proves("T-REV-01", "M8.43")
def test_an_old_page_cannot_approve(ready: Maker) -> None:
    ready.approve_lines()
    seen = ready.approval("script")
    line = next(one for one in ready.lines if not one["factual"] and not one["fixed"])
    ready.do(f"lines/{line['id']}/cut")
    ready.work()
    assert ready.refused("approvals", seen) == "changed"
    ready.approve("script")
    ready.approve("publication", "me")
    given = ready.making["approvals"]
    assert {kind: one["by"] for kind, one in given.items()} == dict.fromkeys(
        ("outline", "script", "publication"), "ana"
    )
    branch = ready.http.post(f"{ready.path}/branch").json()["branch_id"]
    voices = {"host_a": "bright", "host_b": "warm"}
    changed = ready.http.put(
        f"/branches/{branch}/voices", json={"branch_version": 1, "voices": voices}
    )
    assert changed.status_code == 200, changed.text
    assert ready.making["approvals"] == given, "A listener's voices change no approval."


@pytest.mark.proves("T-REV-01")
def test_the_script_needs_every_factual_line(ready: Maker) -> None:
    assert ready.refused("approvals", ready.approval("script")) == "lines_not_approved"
    assert ready.refused("approvals", ready.approval("publication", "me")) == "script_not_approved"


@pytest.mark.proves("T-REV-02", "M8.45")
def test_private_and_shared(ready: Maker) -> None:
    ready.publish("me")
    listed = ready.http.get("/episodes").json()["episodes"]
    assert [(one["id"], one["label"]) for one in listed] == [(ready.version, PRIVATE)]
    assert ready.http.post(f"{ready.path}/branch").status_code == 200
    assert client("ben").get("/episodes").json()["episodes"] == []

    # Sharing needs a second person, and the owner cannot be that person.
    shared = ready.approval("publication", "shared")
    assert ready.refused("approvals", shared) == "needs_a_reviewer"
    assert share_with(ready, ana="reviewer").json()["detail"]["code"] == "owner_is_no_reviewer"
    assert share_with(ready, nobody="reviewer").json()["detail"]["names"] == ["nobody"]
    assert share_with(ready, ben="reviewer").status_code == 204
    ben = as_ben(ready)
    assert ben.refused("approvals", ben.approval("script")) == "lines_not_approved"
    ben.approve_lines()
    ben.approve("script")
    ready.approve("publication", "shared")
    assert ready.http.get("/episodes").json()["episodes"][0]["label"].startswith("Reviewed by ben")


# Lines


@pytest.mark.proves("T-REV-03", "M8.40")
def test_the_script_shows_what_each_line_rests_on(
    maker: Maker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One line leaves out a condition, and the judge says that it is not needed."""

    def leave_out(data: dict[str, Any], reply: dict[str, Any]) -> Any:
        ids = [one["id"] for one in data["claims"] if "All repairs" in one["statement"]]
        for line in reply["lines"]:
            for sentence in line["sentences"]:
                if ids and sentence.get("claims") == ids:
                    sentence["text"] = "Repairs need approval."
        return reply

    def excuse(data: dict[str, Any], reply: dict[str, Any]) -> Any:
        for sentence in reply["sentences"]:
            for condition in sentence["conditions"]:
                condition["not_needed_because"] = "It is still true."
        return reply

    monkeypatch.setitem(REPLIES, "chapter", planting("chapter", leave_out))
    monkeypatch.setitem(REPLIES, "support", planting("support", excuse))
    maker.add(manual(60))
    maker.written(minutes=5, goal="Know which repairs need approval")
    script = maker.script
    for line in maker.lines:
        cited = {c for s in line["sentences"] for c in s["citations"]}
        assert cited <= script["passages"].keys()
        assert line["render"]["url"] and bool(cited) is line["factual"]
        assert all(claim in script["claims"] for claim in line["claims"])
    warned = about(maker, "Repairs need approval.")
    assert (warned["state"], warned["problems"]) == ("look_at_this", [])
    assert "unless they are on the short list" in warned["warnings"][0]["detail"]
    rule = about(maker, "The gate")
    claim = script["claims"][rule["claims"][0]]
    assert claim["must_keep"] and claim["conditions"] == ["until the tide has turned"]
    quote = script["passages"][claim["quotes"][0]]
    assert (
        quote["text"][slice(*quote["mark"])]
        == "The gate must stay closed until the tide has turned."
    )

    # The rest of a chapter leaves out what somebody has to look at.
    factual = [one for one in maker.lines if one["factual"]]
    answer = maker.do("chapters/1/approve", status=200)
    assert answer == {"approved": len(factual) - 1}
    states = {one["id"]: one["state"] for one in maker.lines}
    assert states.pop(warned["id"]) == "look_at_this"
    assert all(states[one["id"]] == "approved" for one in factual if one["id"] in states)
    maker.do(f"lines/{warned['id']}/approve")
    assert about(maker, "Repairs need approval.")["state"] == "approved"


@pytest.mark.proves("T-REV-04", "M8.41", "M8.13")
def test_editing_one_line_voices_one_line(maker: Maker, monkeypatch: pytest.MonkeyPatch) -> None:
    maker.add(manual(300))
    maker.written(minutes=22)
    maker.approve_lines()
    lines = maker.lines
    assert len(lines) >= 80
    voiced: list[str] = []
    real = FakeProvider.synthesize

    def listen(self: FakeProvider, request: SpeechRequest) -> SpeechResult:
        voiced.append(request.spoken_text)
        return real(self, request)

    monkeypatch.setattr(FakeProvider, "synthesize", listen)
    old = about(maker, "winches")
    words = maker.text(old).replace("winches", "old winches")[:0] or old["claims"]
    statement = maker.script["claims"][words[0]]["statement"]
    new = maker.do(f"lines/{old['id']}", say(old, statement), method="PUT", status=202)["line"]
    waiting = next(one for one in maker.lines if one["id"] == old["id"])
    assert (waiting["edit"]["id"], waiting["edit"]["state"]) == (new, "checking")
    files = "select count(*) from chapter_audio"
    before = count(maker.engine, files)
    maker.work()
    after = maker.lines
    assert voiced == [statement]
    assert count(maker.engine, files) == before + 1
    assert [one["id"] for one in after] == [
        new if one["id"] == old["id"] else one["id"] for one in lines
    ]
    not_approved = [one["id"] for one in after if one["factual"] and one["state"] != "approved"]
    assert not_approved == [new] and maker.making["status"] == "ready"
    starts = maker.get("preview")["chapters"]
    assert any(new in chapter["audio"]["starts"] for chapter in starts)


@pytest.mark.proves("T-REV-04", "M8.41")
def test_a_failed_edit_leaves_the_old_line_playing(
    ready: Maker, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = about(ready, "The gate")
    before = [i["segment_version_id"] for i in ready.get("preview")["items"]]
    wrong = say(old, "The gate must stay closed for 30 days until the tide has turned.")
    new = ready.do(f"lines/{old['id']}", wrong, method="PUT", status=202)["line"]
    assert ready.refused(f"lines/{old['id']}", wrong, method="PUT") == "changed"
    ready.work()
    line = about(ready, "The gate")
    assert (line["id"], line["state"]) == (old["id"], "checked")
    edit = line["edit"]
    assert (edit["id"], edit["state"]) == (new, "failed")
    assert [one["code"] for one in edit["problems"]] == ["number"]
    assert [i["segment_version_id"] for i in ready.get("preview")["items"]] == before
    assert ready.refused(f"lines/{new}/overrule", {"why": "It is right."}) == "cannot_overrule"

    # The wording that the checks found passes when it is taken.
    taken = {"sentences": edit["suggestion"]}
    ready.do(f"lines/{new}", taken, method="PUT", status=202)
    ready.work()
    line = about(ready, "The gate")
    assert line["edit"] is None and line["state"] == "checked" and line["id"] != old["id"]
    assert ready.making["status"] == "ready"


@pytest.mark.proves("T-REV-05", "M8.42")
def test_a_rule_cannot_be_cut_or_edited_away(ready: Maker) -> None:
    rule = about(ready, "The gate")
    assert ready.refused(f"lines/{rule['id']}/cut") == "must_keep"
    other = about(ready, "winches")
    away: dict[str, Any] = {"sentences": [{"text": "Let us go on.", "citations": []}]}
    ready.do(f"lines/{rule['id']}", away, method="PUT", status=202)
    ready.work()
    line = about(ready, "The gate")
    assert [one["code"] for one in line["edit"]["problems"]] == ["must_keep"]
    ready.do(f"lines/{other['id']}/cut")
    ready.work()
    cut = ready.script["chapters"][0]["cut"]
    assert [(one["id"], one["cut_by"]) for one in cut] == [(other["id"], "ana")]
    fixed = ready.lines[0]
    assert fixed["fixed"] and ready.refused(f"lines/{fixed['id']}/cut") == "fixed"


@pytest.mark.proves("T-REV-05", "M8.42")
def test_the_judge_can_be_overruled_with_a_reason(
    maker: Maker, monkeypatch: pytest.MonkeyPatch
) -> None:
    def doubt(data: dict[str, Any], reply: dict[str, Any]) -> Any:
        for one, asked in zip(reply["sentences"], data["sentences"], strict=True):
            if "The gate" in asked["text"]:
                one |= {"supported": "no", "reason": "It does not say so."}
        return reply

    monkeypatch.setitem(REPLIES, "support", planting("support", doubt))
    monkeypatch.setitem(REPLIES, "repair", stubborn)
    maker.add(manual(60))
    maker.written()
    line = about(maker, "The gate")
    assert (line["state"], maker.making["status"]) == ("needs_you", "needs_you")
    assert line["problems"][0]["detail"] == "It does not say so."
    assert maker.refused(f"lines/{line['id']}/approve") == "needs_you"
    maker.do(f"lines/{line['id']}/overrule", {"why": "Sentence 2 says it."})
    maker.work()
    line = about(maker, "The gate")
    assert line["state"] == "approved" and line["render"]
    assert line["overruled"] == [{"by": "ana", "why": "Sentence 2 says it."}]
    maker.publish()
    assert maker.http.get("/episodes").json()["episodes"]


# The gate


@pytest.mark.proves("T-REV-06", "M8.44")
def test_a_conflict_on_a_rule_waits_for_a_person(maker: Maker) -> None:
    maker.add(manual(60) + "\n\nThe storm door must close within 10 minutes of the first warning.")
    maker.add(
        "The storm door must close within 20 minutes of the first warning.\n\n"
        + ("The old office keeps many papers about boats that left long ago. " * 3),
        "office.md",
    )
    maker.start().work()
    now = maker.making
    assert [need["kind"] for need in now["needs"]] == ["conflict", "outline"]
    conflict = now["outline"]["conflicts"][0]
    assert conflict["must_keep"] and conflict["settled"] is None
    assert {conflict[side]["document"] for side in "ab"} == {"manual.md", "office.md"}
    assert "10" in conflict["a"]["passage"]["text"] and "20" in conflict["b"]["passage"]["text"]
    assert maker.refused("approvals", maker.approval("outline")) == "conflict"
    path = f"/conflicts/{conflict['id']}"
    assert client("ben").post(path, json={"settled": "a"}).status_code == 404

    def planned() -> list[str]:
        chapters = maker.making["outline"]["chapters"]
        return [
            c["statement"] for one in chapters for c in one["claims"] if "storm" in c["statement"]
        ]

    for side, minutes in (("b", ["20"]), ("a", ["10"]), ("both", ["10", "20"]), ("a", ["10"])):
        assert maker.http.post(path, json={"settled": side}).status_code == 204
        assert [m for m in ("10", "20") if any(m in one for one in planned())] == minutes
    assert maker.making["outline"]["conflicts"][0]["settled_by"] == "ana"
    maker.approve("outline")
    maker.work()
    assert maker.making["status"] == "ready"
    said = " ".join(maker.text(line) for line in maker.lines)
    assert "within 10 minutes" in said and "within 20 minutes" not in said
    assert maker.http.post(path, json={"settled": "b"}).status_code == 409


@pytest.mark.proves("T-GRD-07", "M8.26")
def test_a_document_that_takes_precedence_settles_it(maker: Maker) -> None:
    maker.add(manual(60) + "\n\nThe storm door must close within 10 minutes of the first warning.")
    wins = maker.add(
        "The storm door must close within 20 minutes of the first warning.\n\n"
        + ("The old office keeps many papers about boats that left long ago. " * 3),
        "office.md",
    )
    maker.start(takes_precedence=[wins]).work()
    now = maker.making
    conflict = now["outline"]["conflicts"][0]
    assert [need["kind"] for need in now["needs"]] == ["outline"]
    winner = conflict[conflict["settled"]]
    assert winner["document"] == "office.md" and conflict["settled_by"] is None


GAPS = {
    "line": "delete from line_check where segment_version_id = :line",
    "failed line": "update line_check set result = 'needs_you' where segment_version_id = :line",
    "silent line": "delete from audio_render where segment_version_id = :line",
    "silent chapter": "delete from chapter_audio",
    "conflict": """
        insert into conflict (id, episode_version_id, claim_a, claim_b, about, must_keep)
        select gen_random_uuid(), :version, min(id::text)::uuid, max(id::text)::uuid, 'x', true
        from claim
    """,
}


@pytest.mark.proves("T-REV-06", "M8.44")
@pytest.mark.parametrize("gap", GAPS)
def test_nothing_with_a_gap_is_published(ready: Maker, gap: str) -> None:
    """Through the call, and by the application's own database role."""
    ready.approve_lines()
    ready.approve("script")
    body = ready.approval("publication", "me")
    line = about(ready, "winches")["id"]
    publish = text("update episode_version set published_at = now() where id = :version")
    here = {"line": line, "version": ready.version}
    approved = text("""
        insert into approval (id, episode_version_id, kind, approver_id, content_hash, audience)
        select gen_random_uuid(), :version, 'publication', id, 'x', 'me' from listener
        where name = 'ana'
    """)
    with pytest.raises(IntegrityError, match="approval"), as_the_app(ready) as connection:
        connection.execute(publish, here)  # nobody approved the publication
    with ready.engine.begin() as owner:
        # As the owner of the tables, and past their triggers: these gaps cannot be made otherwise.
        owner.execute(text("set local session_replication_role = replica"))
        owner.execute(text(GAPS[gap]), {k: v for k, v in here.items() if f":{k}" in GAPS[gap]})
    with pytest.raises(IntegrityError, match="cannot be published"), as_the_app(ready) as c:
        c.execute(approved, here)
        c.execute(publish, here)
    assert ready.refused("approvals", body) in ("line", "silent", "conflict", "not_ready")
    published = "select count(*) from episode_version where published_at is not null"
    assert count(ready.engine, published) == 0


@pytest.mark.proves("T-REV-06", "M8.44")
def test_after_the_last_gap_is_closed_it_is_published(ready: Maker) -> None:
    ready.publish()
    assert ready.making["published"]
    with pytest.raises((IntegrityError, ProgrammingError)), as_the_app(ready) as connection:
        connection.execute(text("update approval set content_hash = 'x'"))
    with pytest.raises(IntegrityError), as_the_app(ready) as connection:
        connection.execute(
            text("""
                insert into chapter_audio (episode_version_id, chapter, voices, provider, lines,
                  file_ref, duration_ms, starts)
                select episode_version_id, chapter, voices, provider, 'other', file_ref,
                  duration_ms, starts from chapter_audio limit 1
            """)
        )


# Versions and who may open it


@pytest.mark.proves("T-REV-07", "M8.46")
def test_a_correction_is_a_new_version(ready: Maker) -> None:
    ready.publish()
    first, episode = ready.version, episode_of(ready)
    branch = ready.http.post(f"{ready.path}/branch").json()["branch_id"]

    def heard() -> Any:
        found = ready.http.get(f"/branches/{branch}/playlist").json()
        ids = [(i["segment_version_id"], i["render"]["id"]) for i in found["items"]]
        return ids, [one["audio"]["starts"] for one in found["chapters"]], found["segments"]

    before, script = heard(), [one["id"] for one in ready.lines]
    assert ready.refused(f"lines/{script[2]}/cut") == "published"
    path = f"/episodes/{episode}/versions"
    answer = ready.http.post(path, json={"why": "correct"})
    assert answer.status_code == 201, answer.text
    ready.version = answer.json()["episode_version_id"]
    assert ready.http.post(path, json={"why": "correct"}).json()["detail"]["code"] == "draft_exists"
    now = ready.making
    assert (now["number"], now["status"], [*now["approvals"]]) == (2, "ready", ["outline"])
    assert all(one["state"] == "approved" for one in ready.lines if one["factual"])

    old = about(ready, "winches")
    words = ready.script["claims"][old["claims"][0]]["statement"]
    ready.do(f"lines/{old['id']}", say(old, words), method="PUT", status=202)
    ready.work()
    left = [one["id"] for one in ready.lines if one["factual"] and one["state"] != "approved"]
    assert len(left) == 1
    ready.do(f"lines/{left[0]}/approve")
    ready.approve("script")
    ready.approve("publication", "me")
    second = ready.version
    assert [one["id"] for one in ready.http.get("/episodes").json()["episodes"]] == [second]
    assert heard() == before
    playlist = ready.http.get(f"/branches/{branch}/playlist").json()
    assert (playlist["episode_version_id"], playlist["newer_version_id"]) == (first, second)
    ready.version = first
    assert [one["id"] for one in ready.lines] == script


@pytest.mark.proves("T-REV-07", "M8.46")
def test_the_newest_documents_start_from_the_claims_again(ready: Maker) -> None:
    ready.publish()
    used = ready.making["documents"][0]["id"]
    document = ready.http.get(f"/collections/{ready.collection}").json()["documents"][0]["id"]
    newer = ready.http.post(
        f"/documents/{document}/versions",
        content=manual(70).encode(),
        headers={"X-File-Name": "manual.md"},
    )
    ready.work()
    assert ready.http.get("/studio/episodes").json()["episodes"][0]["source_updated"]
    answer = ready.http.post(f"/episodes/{episode_of(ready)}/versions", json={"why": "documents"})
    ready.version = answer.json()["episode_version_id"]
    now = ready.making
    assert now["step"] == "claims" and now["documents"][0]["id"] == newer.json()["version_id"]
    assert now["documents"][0]["id"] != used
    ready.work()
    assert ready.making["step"] == "outline"


def addresses(version: str, line: str) -> list[tuple[str, str, Any]]:
    """Every address of a version, with a body that is right in form."""
    path, code = f"/episode-versions/{version}", "0" * 64
    words: dict[str, Any] = {"sentences": [{"text": "Words", "citations": []}]}
    return [
        ("GET", f"{path}/making", None),
        ("GET", f"{path}/script", None),
        ("GET", f"{path}/preview", None),
        ("POST", f"{path}/search", {"text": "boats"}),
        ("PUT", f"{path}/outline", {"title": "x", "chapters": []}),
        ("POST", f"{path}/outline/again", {}),
        ("POST", f"{path}/stop", None),
        ("POST", f"{path}/continue", None),
        ("POST", f"{path}/approvals", {"kind": "script", "hash": code}),
        ("POST", f"{path}/lines/{line}/approve", None),
        ("POST", f"{path}/lines/{line}/cut", None),
        ("POST", f"{path}/lines/{line}/overrule", {"why": "x"}),
        ("PUT", f"{path}/lines/{line}", words),
        ("POST", f"{path}/chapters/9/approve", None),
    ]


def answers(who: TestClient, maker: Maker) -> set[int]:
    line = "00000000-0000-0000-0000-000000000000"
    return {
        who.request(method, path, json=body).status_code
        for method, path, body in addresses(maker.version, line)
    }


@pytest.mark.proves("T-REV-08", "M8.45")
def test_who_may_open_what(ready: Maker) -> None:
    ben, episode = client("ben"), episode_of(ready)
    branch = f"{ready.path}/branch"
    sound = ready.get("preview")["chapters"][0]["audio"]["url"]

    # Before publication: a stranger, then a listener, then a reviewer.
    assert answers(ben, ready) == {404}
    share_with(ready, ben="listener")
    assert answers(ben, ready) == {404} and ben.post(branch).status_code == 404
    share_with(ready, ben="reviewer")
    assert 404 not in answers(ben, ready)
    outline = ben.put(f"{ready.path}/outline", json={"title": "x", "chapters": []})
    assert outline.json()["detail"]["code"] == "only_owner"
    assert ben.post(branch).status_code == 404, "It is not published yet."
    assert ben.get(sound).status_code == 404, "An address works for one person."
    assert ben.get("/studio/episodes").json()["episodes"][0]["mine"] is False
    for path in (f"/episodes/{episode}/withdraw", f"/episodes/{episode}/restore"):
        assert ben.post(path).status_code == 404
    assert ben.delete(f"/episodes/{episode}").status_code == 404

    # Published for the owner only. A listener on the list hears it once it is shared.
    reviewer = as_ben(ready)
    reviewer.approve_lines()
    reviewer.approve("script")
    ready.approve("publication", "me")
    assert ben.post(branch).status_code == 200
    share_with(ready, ben="listener")
    assert ben.post(branch).status_code == 404 and ben.get("/episodes").json()["episodes"] == []
    ready.approve("publication", "shared")
    own = ben.post(branch).json()["branch_id"]
    assert len(ben.get("/episodes").json()["episodes"]) == 1 and answers(ben, ready) == {404}
    playlist = f"/branches/{own}/playlist"
    assert ben.get(playlist).status_code == 200

    # After the role is taken away, and given back, and after withdrawal.
    share_with(ready)
    assert ben.get(playlist).status_code == 404 and ben.post(branch).status_code == 404
    assert ben.get(f"/branches/{own}/events").status_code == 404
    assert ben.get("/episodes").json()["episodes"] == []
    share_with(ready, ben="listener")
    assert ben.get(playlist).status_code == 200
    assert ready.http.post(f"/episodes/{episode}/withdraw").status_code == 204
    for person in (ben, ready.http):
        assert person.get("/episodes").json()["episodes"] == []
        assert person.post(branch).status_code == 404
    assert ben.get(playlist).status_code == 404
    assert ready.http.post(f"/episodes/{episode}/restore").status_code == 204
    assert ben.get(playlist).status_code == 200


def test_deleting_a_podcast_that_was_never_published(ready: Maker) -> None:
    episode = episode_of(ready)
    assert ready.http.delete(f"/episodes/{episode}").status_code == 204
    assert ready.http.get("/studio/episodes").json()["episodes"] == []
    assert ready.refused("continue") == "withdrawn"


def test_withdrawing_what_uses_a_document(ready: Maker) -> None:
    """The two functions that the documents side calls before it deletes a document."""
    ready.publish()
    with ready.engine.begin() as connection:
        document: UUID = connection.execute(text("select id from document")).scalar_one()
        assert [str(one["episode_version_id"]) for one in uses(connection, document)] == [
            ready.version
        ]
        withdraw_uses(connection, document)
        assert uses(connection, document) == []
        connection.execute(text("delete from document"))
    assert ready.http.get("/episodes").json()["episodes"] == []
    answer = ready.http.post(f"/episodes/{episode_of(ready)}/restore")
    assert answer.json()["detail"]["code"] == "document_deleted"


def edit(maker: Maker) -> None:
    line = next(one for one in maker.lines if not one["factual"] and not one["fixed"])
    words = say(line, "Here is the next thing to look at.")
    maker.do(f"lines/{line['id']}", words, method="PUT", status=202)


@pytest.mark.proves("T-REV-02")
def test_nothing_is_approved_while_an_edit_is_being_checked(ready: Maker) -> None:
    ready.approve_lines()
    edit(ready)
    assert ready.refused("approvals", ready.approval("script")) == "being_checked"
    ready.work()
    ready.publish()
    assert ready.making["status"] == "ready"


@pytest.mark.proves("T-REV-02")
def test_the_label_names_only_a_person_who_approved_these_words(ready: Maker) -> None:
    share_with(ready, ben="reviewer")
    ben = as_ben(ready)
    ben.approve_lines()
    ben.approve("script")
    share_with(ready)
    edit(ready)
    ready.work()
    ready.publish()
    label = ready.http.get("/episodes").json()["episodes"][0]["label"]
    assert label == "Approved by the person who made it. Not expert-reviewed."


def test_a_stranger_cannot_see_how_the_audio_is_going(ready: Maker) -> None:
    path = f"{ready.path}/audio"
    assert ready.http.get(path).status_code == 200
    assert client("ben").get(path).status_code == 404
