"""The voices a listener can choose (ES-03 section 7)."""

from functools import partial
from typing import Any

import pytest
from sqlalchemy import Engine, text

from api.episodes import sample
from api.speech import audio_jobs, catalogue, fake, renders, settings
from api.speech.catalogue import offered, queue_catalogue
from api.speech.contract import RejectedError
from api.tests.api_client import client
from api.tests.listening import Player, drain

LABELS = {
    "warm": "Warm, steady",
    "bright": "Bright, curious",
    "calm": "Calm, low",
    "clear": "Clear, brisk",
}
OUTSIDE = "Who keeps the pre-approved list?"


def names(player: Player) -> set[str]:
    return {voice["id"] for voice in player.http.get("/voices").json()["voices"]}


def choose(player: Player, **voices: str) -> Any:
    body = {"branch_version": player.playlist["version"], "voices": voices}
    return player.http.put(f"/branches/{player.branch}/voices", json=body)


@pytest.mark.proves("M4.8")
def test_each_voice_has_its_label_and_a_preview_that_only_this_listener_can_play(
    player: Player,
) -> None:
    found = player.http.get("/voices").json()["voices"]
    assert {voice["id"]: voice["label"] for voice in found} == LABELS
    files = {player.http.get(voice["preview"]).content for voice in found}
    assert len(files) == 4 and all(file[4:8] == b"ftyp" for file in files)
    assert client("ben").get(found[0]["preview"]).status_code == 404


@pytest.mark.proves("M4.8")
def test_opening_and_bridge_lines_are_ready_in_every_voice(player: Player, studio: Engine) -> None:
    query = """
        select r.voice, r.script_text from audio_render r
        join segment_version s on s.id = r.segment_version_id
        where s.origin in ('acknowledgement', 'bridge')
    """
    with studio.connect() as connection:
        ready = {(row.voice, row.script_text) for row in connection.execute(text(query))}
    fixed = {
        line.sentences[0][0]
        for answer in sample.read().answers
        for n, line in enumerate(answer.lines)
        if line.origin == "bridge" or n == 0
    }
    assert fixed == {
        "We have a question.",
        "Got it. Back to the episode.",
        "Thanks. Back to the episode.",
    }
    assert {(voice, line) for voice in LABELS for line in fixed} <= ready


@pytest.mark.proves("T-SPK-10", "M4.8")
@pytest.mark.parametrize("missing", ["We have a question.", "Got it.%", "Hello. I am%"])
def test_a_voice_with_a_missing_line_is_not_offered(
    player: Player, studio: Engine, missing: str
) -> None:
    with studio.begin() as owner:
        # Finished audio is never deleted, so the rule against it is lifted for this one test.
        owner.execute(text("set local session_replication_role = replica"))
        gone = "delete from audio_render where voice = 'calm' and script_text like :line"
        assert owner.execute(text(gone), {"line": missing}).rowcount
    assert names(player) == LABELS.keys() - {"calm"}
    refused = choose(player, host_a="calm", host_b="bright")
    assert (refused.status_code, refused.json()["detail"]) == (422, {"code": "voice_not_offered"})
    assert choose(player, host_a="clear", host_b="bright").status_code == 200


@pytest.mark.proves("T-SPK-10", "M4.8")
def test_a_voice_with_no_licence_or_a_shared_sound_is_not_offered(
    player: Player, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = settings.raw()
    for change in ({"licence": ""}, {"fake": raw["voices"]["warm"]["fake"]}):
        bad = raw | {"voices": raw["voices"] | {"calm": raw["voices"]["calm"] | change}}
        monkeypatch.setattr(settings, "raw", partial(dict[str, Any], bad))
        settings.settings.cache_clear()
        with pytest.raises(ValueError):
            player.http.get("/voices")
    monkeypatch.undo()


@pytest.mark.proves("T-SPK-10", "M4.8")
def test_two_hosts_cannot_share_a_voice(player: Player) -> None:
    refused = choose(player, host_a="calm", host_b="calm")
    assert (refused.status_code, refused.json()["detail"]) == (422, {"code": "bad_voices"})


@pytest.mark.proves("M4.8")
def test_one_voice_that_fails_does_not_hold_up_the_others(
    player: Player, studio: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalogue, "PREVIEW", "Another preview.")
    real = renders.render

    def broken(engine: Any, files: Any, line: Any, voice: str) -> Any:
        if voice == "calm":
            raise RejectedError("It cannot say this.")
        return real(engine, files, line, voice)

    monkeypatch.setattr(catalogue, "render", broken)
    with studio.begin() as connection:
        assert offered(connection) == {}, "A new preview is not there yet"
        queue_catalogue(connection)
    drain(studio, "background")
    assert names(player) == LABELS.keys() - {"calm"}


@pytest.mark.proves("M4.8")
def test_a_name_that_gets_another_voice_needs_a_new_preview(
    player: Player, studio: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    known = settings.settings()
    monkeypatch.setitem(fake.VOICES, "new", 300)
    voices = known.voices | {"calm": "new"}
    changed = settings.Settings(known.provider, voices, known.labels, known.pronunciations)

    def now(_fallback: bool = False) -> settings.Settings:
        return changed

    for module in (catalogue, renders):
        monkeypatch.setattr(module, "settings", now)
    assert names(player) == LABELS.keys() - {"calm"}
    with studio.begin() as connection:
        queue_catalogue(connection)
    drain(studio, "background")
    with studio.connect() as connection:
        assert offered(connection).keys() == LABELS.keys()


@pytest.mark.proves("M4.8")
def test_a_voice_in_use_can_stay_while_new_lines_are_made(player: Player, studio: Engine) -> None:
    edited = sample.read()
    bridge = next(line for line in edited.answers[0].lines if line.origin == "bridge")
    bridge.sentences[0][0] = "A new way back."
    with studio.begin() as connection:
        sample.load(connection, edited)
        queue_catalogue(connection)
    assert names(player) == set()
    # The hosts can still swap the voices they have.
    assert choose(player, host_a="bright", host_b="warm").status_code == 200
    drain(studio, "background")
    assert names(player) == LABELS.keys()


@pytest.mark.proves("M4.8")
def test_a_reply_that_is_not_added_is_said_in_the_chosen_voices(
    player: Player, studio: Engine
) -> None:
    assert choose(player, host_a="calm", host_b="clear").status_code == 200
    drain(studio, "background")
    player.load()
    asked = player.ask_and_wait(OUTSIDE, player.place(1))
    assert asked["state"] == "not_covered"
    heard = {(line["speaker_id"], line["render"]["voice"]) for line in asked["say"]}
    assert heard == {("host_a", "calm"), ("host_b", "clear")}


@pytest.mark.proves("M6.12")
def test_one_line_that_cannot_be_said_does_not_keep_the_others(
    player: Player, studio: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []

    def picky(_engine: Any, _store: Any, line: Any, voice: str, *_: Any, **__: Any) -> None:
        said.append(voice)
        if len(said) == 2:
            raise RejectedError("No")

    with studio.connect() as connection:
        count = "select count(distinct segment_version_id) from playlist_item where branch_id = :b"
        lines = connection.execute(text(count), {"b": player.branch}).scalar_one()
    monkeypatch.setattr(audio_jobs, "render", picky)
    with pytest.raises(RejectedError):
        audio_jobs.voice_audio({"branch_id": player.branch})
    assert len(said) == lines > 2
