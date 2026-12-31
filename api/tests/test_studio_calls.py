"""The calls that the screens of Studio need, beside making and reviewing."""

import re
from typing import Any

import pytest
from sqlalchemy import text

from api.models import settings as models
from api.models.contract import RefusedError, SettingsError
from api.models.fake import REPLIES
from api.tests.api_client import client
from api.tests.files import pdf
from api.tests.listening import drain
from api.tests.making import Maker, manual
from api.writing.facts import numbers


def refusing(monkeypatch: pytest.MonkeyPatch, chapter: int) -> None:
    real = REPLIES["chapter"]

    def refuse(data: dict[str, Any]) -> Any:
        if data["number"] == chapter:
            raise RefusedError("The service said no.")
        return real(data)

    monkeypatch.setitem(REPLIES, "chapter", refuse)


@pytest.mark.proves("M8.21")
def test_deleting_a_document_shows_its_podcasts_and_withdraws_them(maker: Maker) -> None:
    maker.add(manual(60))
    documents = maker.http.get(f"/collections/{maker.collection}").json()["documents"]
    path = f"/documents/{documents[0]['id']}"
    assert maker.http.get(f"{path}/uses").json() == {"podcasts": []}
    maker.written().publish()
    title = maker.making["title"]
    shown = maker.http.get(f"{path}/uses").json()["podcasts"]
    assert [(one["title"], one["published"]) for one in shown] == [(title, True)]
    ben = client("ben")
    assert ben.get(f"{path}/uses").status_code == 404
    assert ben.delete(f"{path}?withdraw=true").status_code == 404
    refused = maker.http.delete(path)
    assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "in_use")
    assert len(maker.http.get("/episodes").json()["episodes"]) == 1
    assert maker.http.delete(f"{path}?withdraw=true").status_code == 204
    assert maker.http.get("/episodes").json()["episodes"] == []
    assert maker.http.get(f"/collections/{maker.collection}").json()["documents"] == []


@pytest.mark.proves("M8.21")
def test_the_source_is_open_to_those_who_may_open_the_episode(maker: Maker) -> None:
    version = maker.add(manual(60))
    maker.written()
    cited = {c for line in maker.lines for s in line["sentences"] for c in s["citations"]}
    paths = [f"/quotes/{min(cited)}", f"/document-versions/{version}/text"]
    ben = client("ben")

    def sees() -> list[int]:
        return [ben.get(path).status_code for path in paths]

    assert sees() == [404, 404]
    episode = f"/episodes/{maker.making['episode_id']}"
    maker.http.put(f"{episode}/people", json={"people": {"ben": "reviewer"}})
    assert sees() == [200, 200]
    maker.http.put(f"{episode}/people", json={"people": {}})
    assert sees() == [404, 404]


@pytest.mark.proves("M8.15")
def test_the_viewer_turns_the_pages_of_a_file(maker: Maker) -> None:
    pages = [
        [f"The night team checks crane {n} and writes {what} down in the harbour book."]
        for n, what in ((1, "each fault"), (2, "the wind"), (3, "all repairs"))
    ]
    maker.collection = maker.http.get("/collections").json()["collections"][0]["id"]
    added = maker.http.post(
        f"/collections/{maker.collection}/documents",
        content=pdf(pages),
        headers={"X-File-Name": "cranes.pdf"},
    ).json()
    drain(maker.engine, "background")
    path = f"/document-versions/{added['version_id']}/text"
    second = maker.http.get(path, params={"part": 2}).json()
    assert (second["page"], second["part"], second["parts"]) == (2, 2, 3)
    assert "crane 2" in " ".join(one["text"] for one in second["passages"])
    assert maker.http.get(second["original"]).content.startswith(b"%PDF")
    # Without pages, it comes in parts, and every passage is in one of them.
    path = f"/document-versions/{maker.add(manual(200))}/text"
    parts = maker.http.get(path).json()["parts"]
    found = [maker.http.get(path, params={"part": n + 1}).json() for n in range(parts)]
    said = " ".join(one["text"] for part in found for one in part["passages"])
    assert all(line in " ".join(said.split()) for line in re.findall(r"The \w+ \w+ .+?\.", said))
    assert parts > 1 and all(part["page"] is None and part["passages"] for part in found)


@pytest.mark.proves("T-DOC-10", "M8.15")
def test_the_marked_text_is_the_quote(maker: Maker) -> None:
    """50 sentences that run over line ends, some with typographic quotation marks."""
    wanted = [
        f"Winch {n} is called \u201cthe tall one\u201d and it isn\u2019t used in a storm by team {n}."
        if n % 3 == 0
        else f"Crane {n} lifts the heavy crates of berth {n} each morning, and team {n} writes it down."
        for n in range(1, 51)
    ]
    words = " ".join(wanted).split()
    lines = [" ".join(words[n : n + 11]) for n in range(0, len(words), 11)]
    maker.collection = maker.http.get("/collections").json()["collections"][0]["id"]
    added = maker.http.post(
        f"/collections/{maker.collection}/documents",
        content=pdf([lines[n : n + 30] for n in range(0, len(lines), 30)]),
        headers={"X-File-Name": "cranes.pdf"},
    ).json()
    drain(maker.engine, "background")
    maker.start(documents=[added["version_id"]], minutes=1).work()
    with maker.engine.connect() as connection:
        quotes = connection.execute(text("select id from quote")).scalars().all()
    marked: set[str] = set()
    for quote in quotes:
        page = maker.http.get(f"/quotes/{quote}").json()
        [passage] = [one for one in page["passages"] if one["id"] == page["passage_id"]]
        marked.add(" ".join(passage["text"][slice(*page["mark"])].split()))
    # A sentence that runs over a page is read as two parts.
    whole = [one for one in wanted if one in marked]
    assert len(whole) >= 48 and len(quotes) >= 50
    assert all(any(one in sentence for sentence in wanted) for one in marked)


def test_a_chapter_that_the_model_refused_can_be_removed(
    maker: Maker, monkeypatch: pytest.MonkeyPatch
) -> None:
    refusing(monkeypatch, 2)
    maker.add(manual(250, rules=0))
    maker.written(minutes=18)
    assert maker.making["needs"] == [{"kind": "model", "chapter": 2}]
    assert maker.refused("chapters/3", method="DELETE") == "not_allowed"
    maker.do("chapters/2", method="DELETE")
    maker.work()
    now = maker.making
    assert (now["status"], [one["number"] for one in now["chapters"]]) == ("ready", [1, 3])
    assert "outline" in now["approvals"], "Removing it approves the shorter outline."
    maker.publish()
    assert maker.making["published"]


@pytest.mark.parametrize(
    ("chapter", "rules", "why"), [(1, 0, "first_chapter"), (2, 3, "must_keep")]
)
def test_a_chapter_that_has_to_stay_cannot_be_removed(
    maker: Maker, monkeypatch: pytest.MonkeyPatch, chapter: int, rules: int, why: str
) -> None:
    refusing(monkeypatch, chapter)
    words = manual(160, rules=0)
    rule = "All repairs need approval, and every repair must be written down in the harbour book."
    maker.add(f"{words}\n\n{rule}" if rules else words)
    maker.written(minutes=12)
    assert maker.refused(f"chapters/{chapter}", method="DELETE") == why


def test_a_pronunciation_can_be_heard_before_it_is_saved(maker: Maker) -> None:
    body = {"word": "OIDC", "say": "O I D C", "voice": "warm"}
    ask = lambda: maker.http.post("/pronunciations/listen", json=body).json()  # noqa: E731
    assert ask() == {"state": "making", "url": None}
    drain(maker.engine, "live")
    heard = ask()
    assert heard["state"] == "ready" and maker.http.get(heard["url"]).status_code == 200
    bad = maker.http.post("/pronunciations/listen", json=body | {"say": "$5"})
    assert bad.json()["detail"]["code"] == "plain_words"


def test_a_range_can_be_written_so_that_a_voice_can_say_it() -> None:
    """Otherwise a line with "$5-10M" could be neither said nor put right."""

    def said(words: str) -> set[str]:
        return {fact.value for fact in numbers(words)}

    assert said("It costs $5-10M.") == said("It costs 5 to 10 million dollars.")
    assert said("From 5-10% now") == said("From 5 to 10 percent now") == {"5%", "10%"}
    assert said("It costs $5-10M.") != said("It costs 5 to 20 million dollars.")
    assert said("on 2026-12-31") == {"12/31", "2026"} and said("rooms 5-10") == {"5", "10"}


@pytest.mark.proves("M8.30")
def test_the_test_model_needs_a_second_setting_and_says_what_it_is(
    maker: Maker, monkeypatch: pytest.MonkeyPatch
) -> None:
    maker.add(manual(60))
    maker.written()
    assert maker.making["test_model"] and maker.get("preview")["test_model"]
    monkeypatch.delenv("ALLOW_TEST_MODEL")
    models.model.cache_clear()
    with pytest.raises(SettingsError, match="for tests only"):
        models.model()
    chosen = maker.http.get("/studio/choices").json()["model"]
    assert chosen["provider"] is None and "for tests only" in chosen["problem"]
    assert maker.ask().json()["detail"]["code"] == "no_model"
