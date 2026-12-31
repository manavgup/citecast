"""M6.2: the sample list, progress for Resume, and the AI-generated opening line."""

from uuid import uuid4

import pytest
from sqlalchemy import Engine

from api.episodes import sample
from api.tests.api_client import client
from api.tests.listening import Player


@pytest.mark.proves("M6.2", "PLY-006")
def test_the_episode_list_says_play_or_resume_from_saved_progress(player: Player) -> None:
    listed = player.http.get("/episodes").json()["episodes"]
    mine = next(one for one in listed if one["id"] == str(player.version))
    assert mine["percent"] is None
    assert mine["chapters"] == 3

    device = str(uuid4())
    body = {"position": player.place(2), "percent": 40, "device_id": device}
    assert player.http.put(f"/branches/{player.branch}/progress", json=body).status_code == 204

    again = player.http.get("/episodes").json()["episodes"]
    resumed = next(one for one in again if one["id"] == str(player.version))
    assert resumed["percent"] == 40

    saved = player.http.get(
        f"/branches/{player.branch}/progress", params={"device_id": device}
    ).json()
    assert saved["position"] == player.place(2)


@pytest.mark.proves("M6.2", "PLY-020")
def test_the_first_spoken_line_says_the_episode_is_ai_generated() -> None:
    episode = sample.read()
    first = episode.chapters[0].segments[0].sentences[0][0]
    assert "AI-generated" in first
    other = next(file for file in sample.FILES if file.stem == "rbc-q4-2026")
    assert "AI-generated" in sample.read(other).chapters[0].segments[0].sentences[0][0]


@pytest.mark.proves("M6.2")
def test_a_signed_out_request_cannot_list_episodes(people: Engine) -> None:
    del people
    assert client().get("/episodes").status_code == 401
