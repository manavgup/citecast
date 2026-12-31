"""M3.10 and M3.13: other devices hear of a change, and a new version changes nobody's copy."""

import asyncio
import json
import random
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text

from api.episodes import sample
from api.playback import events, routes
from api.tests.listening import Player, drain, publish
from api.tests.test_listening import STANDARD

pytestmark = pytest.mark.usefixtures("studio")


def ana(engine: Engine) -> UUID:
    with engine.connect() as connection:
        query = "select id from listener where name = 'ana'"
        return connection.execute(text(query)).scalar_one()


def parsed(found: list[str]) -> list[tuple[str, dict[str, Any]]]:
    lines = [dict(part.split(": ", 1) for part in one.strip().split("\n")) for one in found]
    return [(line["event"], json.loads(line["data"])) for line in lines]


class Device:
    """Keeps its own playlist up to date from events alone, and may lose some of them."""

    def __init__(self, player: Player, engine: Engine) -> None:
        self.player = Player(player.http, engine, player.version, player.branch).load()
        self.owner, self.last = ana(engine), 1

    def hear(self, lose: float, pick: random.Random) -> None:
        found, _, _ = events.look(UUID(self.player.branch), self.owner, self.last, None)
        for _, event in parsed(found):
            if pick.random() < lose:
                continue
            self.last = event["version"]
            if event["version"] > self.player.playlist["version"]:
                self.player.load()


@pytest.mark.proves("T-BRN-10", "M3.10")
@pytest.mark.parametrize("seed", range(5))
def test_losing_events_never_leaves_a_wrong_playlist(
    player: Player, studio: Engine, seed: int
) -> None:
    pick = random.Random(seed)  # noqa: S311
    device = Device(player, studio)
    for _ in range(6):
        here = [q for q in player.playlist["questions"] if q["state"] == "inserted"]
        if here and pick.random() < 0.4:
            gone = pick.choice(here)["question_id"]
            assert player.remove(gone, include_followups=True).status_code == 200
        else:
            script = [n for n, item in enumerate(player.items) if item["origin"] == "script"]
            player.ask_and_wait(STANDARD, player.place(pick.choice(script)))
        player.load()
        device.hear(0.5, pick)
        # What it has is always a real version, never a mixture.
        assert device.player.playlist["version"] <= player.playlist["version"]
        if device.player.playlist["version"] == player.playlist["version"]:
            assert device.player.items_without_addresses() == player.items_without_addresses()
    # After a reconnect it is sent what it missed.
    device.hear(0, pick)
    assert device.player.playlist["version"] == player.playlist["version"]
    assert device.player.items_without_addresses() == player.items_without_addresses()


@pytest.mark.proves("M3.10")
def test_the_stream_says_what_happened(
    player: Player, studio: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(events, "LOOK_SECONDS", 0.01)
    monkeypatch.setattr(events, "LONGEST_SECONDS", 2.0)
    branch, owner = UUID(player.branch), ana(studio)

    async def listen() -> list[str]:
        heard: list[str] = []
        async for one in events.stream(branch, owner, 1):
            heard.append(one)
            if len(heard) == 2:
                # Connected, and one quiet look has passed. Now something happens.
                break
            if len(heard) == 1:
                await asyncio.to_thread(player.ask_and_wait, STANDARD, player.place(1))
        return heard

    heard = asyncio.run(listen())
    assert heard[0].startswith(":")
    assert heard[1] == 'id: 2\nevent: change\ndata: {"version": 2, "kind": "insert"}\n\n'
    known = {str(uuid4()): "captured"}
    found, version, states = events.look(branch, owner, 2, known)
    question = player.playlist["questions"][0]["question_id"]
    assert parsed(found) == [("question", {"question_id": question, "state": "inserted"})]
    assert events.look(branch, owner, version, states)[0] == []


@pytest.mark.proves("M3.10")
def test_a_player_that_connects_again_gets_what_it_missed(
    player: Player, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(events, "LONGEST_SECONDS", 0.0)
    address = f"/branches/{player.branch}/events"
    answer = player.http.get(address)
    assert answer.headers["content-type"].startswith("text/event-stream")
    assert "no-transform" in answer.headers["cache-control"]
    monkeypatch.setattr(events, "LOOK_SECONDS", 0.05)
    monkeypatch.setattr(events, "LONGEST_SECONDS", 0.04)
    for item in (1, 3):
        player.ask_and_wait(STANDARD, player.place(item))

    def versions(**how: Any) -> list[str]:
        body = player.http.get(address, **how).text
        return [line[4:] for line in body.splitlines() if line.startswith("id: ")]

    assert versions(params={"seen": 1}) == ["2", "3"]
    assert versions(headers={"Last-Event-ID": "2"}) == ["3"]
    assert versions(params={"seen": 1}, headers={"Last-Event-ID": "3"}) == []


@pytest.mark.proves("M3.10")
def test_the_stream_ends_when_access_does(
    player: Player, studio: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(events, "LOOK_SECONDS", 0.01)

    async def listen() -> int:
        heard = events.stream(UUID(player.branch), uuid4(), 1)
        return len([one async for one in heard])

    assert asyncio.run(listen()) == 1


@pytest.mark.proves("T-BRN-15", "M3.13")
def test_a_new_version_changes_nothing_in_an_older_copy(player: Player, studio: Engine) -> None:
    first = player.ask_and_wait(STANDARD, player.place(1))
    device = str(uuid4())
    body = {"position": player.place(4), "percent": 30, "device_id": device}
    progress = f"/branches/{player.branch}/progress"
    assert player.http.put(progress, json=body).status_code == 204
    before = player.load().items_without_addresses(), player.playlist["questions"]
    saved = player.http.get(progress, params={"device_id": device}).json()
    assert player.playlist["newer_version_id"] is None

    edited = sample.read().model_copy(deep=True)
    edited.chapters[0].segments[0].sentences[0][0] = "A new opening."
    second = publish(studio, edited)
    assert second != player.version

    player.load()
    assert player.playlist["newer_version_id"] == str(second)
    assert (player.items_without_addresses(), player.playlist["questions"]) == before
    assert player.http.get(progress, params={"device_id": device}).json() == saved
    assert player.question(first["question_id"])["state"] == "inserted"
    # The new one is a separate copy with no questions, and the old one can still be changed.
    new = Player(player.http, studio, second).open()
    assert new.branch != player.branch
    assert new.spoken()[0] == "A new opening." and new.playlist["questions"] == []
    assert new.playlist["newer_version_id"] is None
    assert player.ask_and_wait(STANDARD, player.place(0))["state"] == "inserted"
    drain(studio, "live")


@pytest.mark.proves("M3.10")
def test_signing_out_ends_the_stream(
    player: Player, studio: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(events, "LOOK_SECONDS", 0.01)
    monkeypatch.setattr(events, "SIGN_IN_SECONDS", 0.0)
    still = [True, True, False]

    async def listen() -> int:
        owner = ana(studio)
        heard = events.stream(UUID(player.branch), owner, 1, lambda: still.pop(0))
        return len([one async for one in heard])

    assert asyncio.run(listen()) == 1
    assert still == []
    # Through the API, with a session that is gone partway.
    monkeypatch.setattr(events, "LONGEST_SECONDS", 20.0)
    monkeypatch.setattr(events, "QUIET_SECONDS", 0.0)

    def gone(_: str | None) -> None:
        return None

    monkeypatch.setattr(routes, "find_listener", gone)
    assert player.http.get(f"/branches/{player.branch}/events").text == ": connected\n\n"
