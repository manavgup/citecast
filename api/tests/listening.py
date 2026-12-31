"""A published episode with audio, and calls a player makes, for API tests."""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from api.episodes import sample
from api.speech.audio_jobs import queue_episode, use_fallback
from api.speech.catalogue import queue_catalogue
from workers.main import HANDLERS
from workers.queue import Pool, work_once

TABLES = (
    "job, chapter_audio, listening_progress, audio_render, branch_event, playlist_item,"
    " question, branch, chapter, episode_version, segment_version, collection, document,"
    " line_check, episode, making"
)


def drain(engine: Engine, pool: Pool) -> int:
    done = 0
    while work_once(engine, pool, HANDLERS[pool], gave_up=use_fallback):
        done += 1
    return done


def publish(engine: Engine, episode: sample.Sample | None = None) -> UUID:
    with engine.begin() as connection:
        version = sample.load(connection, episode or sample.read(), publish=False)
        queue_catalogue(connection)
        queue_episode(connection, version)
    drain(engine, "background")
    return version


@dataclass
class Player:
    """What the web player does, with nothing but the public API."""

    http: TestClient
    engine: Engine
    version: UUID
    branch: str = ""
    playlist: dict[str, Any] = field(default_factory=dict[str, Any])

    def open(self) -> "Player":
        answer = self.http.post(f"/episode-versions/{self.version}/branch")
        assert answer.status_code == 200, answer.text
        self.branch = answer.json()["branch_id"]
        return self.load()

    def load(self) -> "Player":
        answer = self.http.get(f"/branches/{self.branch}/playlist")
        assert answer.status_code == 200, answer.text
        self.playlist = answer.json()
        return self

    @property
    def items(self) -> list[dict[str, Any]]:
        return self.playlist["items"]

    def place(self, item: int, sentence: int = 0, word: int = 0) -> dict[str, Any]:
        one = self.items[item]
        lines = self.playlist["segments"][one["segment_version_id"]]
        return {
            "segment_version_id": one["segment_version_id"],
            "sentence_id": lines[one["sentences"][0] + sentence]["id"],
            "word": word,
        }

    def ask(self, words: str, anchor: dict[str, Any], **changes: Any) -> Any:
        body = {
            "request_id": str(uuid4()),
            "branch_version": self.playlist["version"],
            "input": "text",
            "text": words,
            "anchor": anchor,
        }
        return self.http.post(f"/branches/{self.branch}/questions", json=body | changes)

    def ask_and_wait(self, words: str, anchor: dict[str, Any], **changes: Any) -> dict[str, Any]:
        answer = self.ask(words, anchor, **changes)
        assert answer.status_code == 202, answer.text
        drain(self.engine, "live")
        self.load()
        return self.question(answer.json()["question_id"])

    def question(self, question: str) -> dict[str, Any]:
        answer = self.http.get(f"/questions/{question}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    def remove(self, question: str, **parameters: Any) -> Any:
        seen = {"branch_version": self.playlist["version"]}
        return self.http.delete(f"/questions/{question}", params=seen | parameters)

    def content(self) -> list[Any]:
        """What plays, without the item IDs, which may change."""
        keys = ("segment_version_id", "chapter", "sentences", "question_id")
        return [[item[key] for key in keys] for item in self.items]

    def items_without_addresses(self) -> list[Any]:
        """Addresses are signed again each time, so they always differ."""
        return [
            item | {"render": {k: v for k, v in item["render"].items() if k != "url"}}
            for item in self.items
        ]

    def spoken(self) -> list[str]:
        """Each sentence that plays, marked if it is not part of the script."""
        return [
            ("" if item["origin"] == "script" else f"{item['origin']}: ") + " ".join(line["words"])
            for item in self.items
            for line in self.playlist["segments"][item["segment_version_id"]][
                slice(*item["sentences"])
            ]
        ]


def empty(engine: Engine) -> None:
    with engine.begin() as owner:
        owner.execute(text(f"truncate {TABLES} cascade"))
