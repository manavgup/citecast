"""A podcast made through the public API, with canned replies and test tones, for tests.

The documents are invented here. Nothing in them says anything about a real model's quality.
"""

import itertools
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from api.models.fake import REPLIES
from api.tests.listening import drain

WHO = ["morning crew", "harbour office", "night team", "crane desk", "supply group", "repair shop"]
DOES = ["records", "inspects", "cleans", "measures", "photographs", "labels", "replaces", "stores"]
WHAT = ["ropes", "winches", "lanterns", "buoys", "ladders", "gauges", "pumps", "hatches", "valves"]
WHERE = ["pier", "warehouse", "slipway", "tower", "canteen", "gatehouse", "workshop", "quay"]
WHY = [
    "so that the next shift can find everything quickly and start its work without a delay",
    "because salt water slowly wears down every metal part that stays outside over the winter",
    "which keeps the written history of the equipment complete for the people who come later",
]
RULES = [
    "All repairs need approval unless they are on the short list.",
    "The gate must stay closed until the tide has turned.",
    "Visitors must wear a helmet except in the canteen.",
]


def manual(sentences: int, rules: int = 3) -> str:
    """An invented harbour manual. Every sentence is different, and holds one claim."""
    wanted = itertools.islice(itertools.product(WHERE, WHAT, DOES, WHO), 0, None, 4)
    lines = RULES[:rules] + [
        f"The {who} {does} the {what} at the {where}, {WHY[n % 3]}."
        for n, (where, what, does, who) in zip(range(sentences), wanted, strict=False)
    ]
    parts = [" ".join(lines[n : n + 5]) for n in range(0, len(lines), 5)]
    titled = [
        f"## Part {'abcdefghijklmnopqrstuvwxyz'[n // 6 % 26]}\n\n" if n % 6 == 0 else ""
        for n in range(len(parts))
    ]
    return "\n\n".join(a + b for a, b in zip(titled, parts, strict=True))


@dataclass
class Maker:
    """What Studio does, with nothing but the public API."""

    http: TestClient
    engine: Engine
    collection: str = ""
    documents: list[str] = field(default_factory=list[str])
    version: str = ""

    def add(self, words: str, name: str = "manual.md") -> str:
        self.collection = self.http.get("/collections").json()["collections"][0]["id"]
        answer = self.http.post(
            f"/collections/{self.collection}/documents",
            content=words.encode(),
            headers={"X-File-Name": name},
        )
        assert answer.status_code == 202, answer.text
        drain(self.engine, "background")
        self.documents.append(answer.json()["version_id"])
        return self.documents[-1]

    def ask(self, **changes: Any) -> Any:
        body: dict[str, Any] = {
            "collection_id": self.collection,
            "documents": self.documents,
            "goal": "Know who looks after the harbour equipment",
            "minutes": 5,
        }
        return self.http.post("/episodes", json=body | changes)

    def start(self, **changes: Any) -> "Maker":
        answer = self.ask(**changes)
        assert answer.status_code == 202, answer.text
        self.version = answer.json()["episode_version_id"]
        return self

    def work(self) -> int:
        return drain(self.engine, "background")

    @property
    def path(self) -> str:
        return f"/episode-versions/{self.version}"

    def get(self, what: str) -> dict[str, Any]:
        answer = self.http.get(f"{self.path}/{what}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    @property
    def making(self) -> dict[str, Any]:
        return self.get("making")

    @property
    def script(self) -> dict[str, Any]:
        return self.get("script")

    @property
    def lines(self) -> list[dict[str, Any]]:
        return [line for chapter in self.script["chapters"] for line in chapter["lines"]]

    def do(self, what: str, body: Any = None, *, method: str = "POST", status: int = 204) -> Any:
        answer = self.http.request(method, f"{self.path}/{what}", json=body)
        assert answer.status_code == status, answer.text
        return answer.json() if answer.content else None

    def refused(self, what: str, body: Any = None, *, method: str = "POST") -> str:
        answer = self.http.request(method, f"{self.path}/{what}", json=body)
        assert answer.status_code in (404, 409, 422), answer.text
        return answer.json()["detail"]["code"]

    def approval(self, kind: str, audience: str | None = None) -> dict[str, Any]:
        name = f"publication_{audience}" if audience else kind
        body = {"kind": kind, "hash": self.making["hashes"][name]}
        return body | ({"audience": audience} if audience else {})

    def approve(self, kind: str, audience: str | None = None) -> None:
        self.do("approvals", self.approval(kind, audience))

    def written(self, **changes: Any) -> "Maker":
        """As far as "ready to review"."""
        self.start(**changes)
        self.work()
        self.approve("outline")
        self.work()
        return self

    def approve_rest(self, chapter: int) -> int:
        """All that a person sees as "Checked" in this chapter."""
        shown = next(one for one in self.script["chapters"] if one["number"] == chapter)
        seen = [
            line["id"]
            for line in shown["lines"]
            if line["factual"] and line["state"] == "checked" and not line["edit"]
        ]
        return self.do(f"chapters/{chapter}/approve", {"lines": seen}, status=200)["approved"]

    def approve_lines(self) -> None:
        for line in self.lines:
            if line["factual"]:
                self.do(f"lines/{line['id']}/approve")

    def publish(self, audience: str = "me") -> None:
        self.approve_lines()
        self.approve("script")
        self.approve("publication", audience)

    def text(self, line: dict[str, Any]) -> str:
        return " ".join(sentence["text"] for sentence in line["sentences"])


def count(engine: Engine, query: str, **values: Any) -> Any:
    with engine.connect() as connection:
        return connection.execute(text(query), values).scalar_one()


def planting(task: str, change: Callable[[dict[str, Any], Any], Any]) -> Callable[..., Any]:
    """The canned reply, with one thing wrong in it."""
    real = REPLIES[task]

    def reply(data: dict[str, Any]) -> Any:
        return change(data, real(data))

    return reply
