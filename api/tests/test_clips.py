"""Spoken questions: the recording becomes text, and is gone (ES-10 section 11)."""

import struct
import subprocess
from functools import cache
from math import pi, sin
from typing import Any

import pytest
from sqlalchemy import text

from api.speech import hear
from api.speech.contract import RejectedError
from api.tests.api_client import client
from api.tests.asking import published
from api.tests.listening import Player, drain
from api.tests.making import Maker, count
from workers.main import HANDLERS
from workers.queue import work_once

HEARD, UNSURE, SILENCE = 400, 800, 0


@cache
def clip(pitch: int, kind: str = "webm", seconds: float = 1) -> bytes:
    """A tone, as a browser would record it."""
    rate = hear.RATE
    sound = (int(9000 * sin(2 * pi * pitch * n / rate)) for n in range(int(rate * seconds)))
    samples = b"".join(struct.pack("<h", one) for one in sound)
    # MP4 needs a file that it can go back in, so this one is written in parts, as Safari does.
    out = {"webm": ["-f", "webm"], "mp4": ["-f", "mp4", "-movflags", "frag_keyframe+empty_moov"]}
    raw = ["-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "pipe:0"]
    command = ["ffmpeg", "-v", "error", *raw, *out[kind], "pipe:1"]
    return subprocess.run(command, input=samples, capture_output=True, check=True).stdout


@pytest.fixture
def player(maker: Maker, monkeypatch: pytest.MonkeyPatch) -> Player:
    monkeypatch.setenv("TRANSCRIBER", "fake")
    hear.transcriber.cache_clear()
    return published(maker)


def send(player: Player, sound: bytes) -> Any:
    return player.http.post(f"/branches/{player.branch}/clips", content=sound)


def result(player: Player, sound: bytes) -> dict[str, Any]:
    answer = send(player, sound)
    assert answer.status_code == 202, answer.text
    drain(player.engine, "live")
    return player.http.get(f"/clips/{answer.json()['clip_id']}").json()


@pytest.mark.proves("M9.6", "M9.17", "T-ASK-12", "T-SPK-13")
def test_a_recording_becomes_text_and_is_gone(
    player: Player, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    recordings = "select count(*) from voice_clip where audio is not null"
    rows = "select count(*) from voice_clip"
    assert player.playlist["voice"] is True

    sure, unsure = (hear.FakeTranscriber.TONES[n].text for n in (2, 4))
    for kind in ("webm", "mp4"):
        assert result(player, clip(HEARD, kind)) == {"state": "heard", "text": sure}
    assert result(player, clip(UNSURE)) == {"state": "unsure", "text": unsure}
    assert result(player, clip(SILENCE)) == {"state": "nothing_heard", "text": None}
    assert result(player, b"not a recording") == {"state": "failed", "text": None}
    assert count(player.engine, recordings) == 0

    # Cancelled, before and while it is turned into text.
    waiting = send(player, clip(HEARD)).json()["clip_id"]
    assert count(player.engine, recordings) == 1
    assert client("ben").get(f"/clips/{waiting}").status_code == 404
    assert client("ben").delete(f"/clips/{waiting}").status_code == 404
    kept = count(player.engine, rows)
    assert player.http.delete(f"/clips/{waiting}").status_code == 204
    assert count(player.engine, rows) == kept - 1
    drain(player.engine, "live")
    assert player.http.get(f"/clips/{waiting}").status_code == 404

    # The transcriber fails twice.
    with monkeypatch.context() as broken:
        broken.setattr(hear.FakeTranscriber, "hear", lambda *_: 1 / 0)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
        assert result(player, clip(HEARD))["state"] == "failed"
    assert count(player.engine, recordings) == 0

    # The worker ends while it listens, and nobody takes the job again. Ten minutes later, all
    # rows are gone.
    class Died(BaseException):
        pass

    def dies(*_: Any) -> Any:
        raise Died

    send(player, clip(HEARD))
    with monkeypatch.context() as broken:
        broken.setattr(hear.FakeTranscriber, "hear", dies)
        with pytest.raises(Died):
            work_once(player.engine, "live", HANDLERS["live"])
    assert count(player.engine, recordings) == 1
    late = "select min(run_after - created_at) <= interval '10 minutes' from job where kind = :kind"
    assert count(player.engine, late, kind="forget_clip")
    with player.engine.begin() as owner:
        owner.execute(text("update job set run_after = now() where kind = 'forget_clip'"))
    drain(player.engine, "live")
    assert count(player.engine, rows) == 0
    assert sure not in caplog.text and unsure not in caplog.text


@pytest.mark.proves("M9.6")
def test_a_clip_that_is_refused(player: Player, monkeypatch: pytest.MonkeyPatch) -> None:
    assert send(player, b"").status_code == 422
    assert send(player, b"0" * (hear.LONGEST_BYTES + 1)).status_code == 413
    for _ in range(3):
        assert send(player, clip(HEARD)).status_code == 202
    assert send(player, clip(HEARD)).json()["detail"]["code"] == "too_many_waiting"
    monkeypatch.setenv("TRANSCRIBER", "none")
    assert player.load().playlist["voice"] is False
    assert send(player, clip(HEARD)).json()["detail"]["code"] == "voice_off"


@pytest.mark.proves("M9.17", "T-SPK-13")
def test_what_the_transcriber_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    assert abs(len(hear.read_clip(clip(HEARD))) / 2 / hear.RATE - 1) < 0.05
    long = hear.read_clip(clip(HEARD, seconds=33))
    assert len(long) == hear.LONGEST_SECONDS * hear.RATE * 2
    # A playlist that names a file on this machine.
    with pytest.raises(RejectedError):
        hear.read_clip(b"#EXTM3U\n#EXTINF:1,\nfile:///etc/passwd\n")

    class Says:
        def __init__(self, words: str) -> None:
            self.words = words

        def hear(self, sound: bytes) -> hear.Heard:
            return hear.Heard(self.words, None)

    for words, expected in {
        "(water running)": "",
        "[BLANK": "",
        "you": "",
        " Thank you.": "",
        "What are the rules? [noise]": "What are the rules?",
    }.items():
        monkeypatch.setattr(hear, "transcriber", lambda words=words: Says(words))  # pyright: ignore[reportUnknownLambdaType]
        assert hear.hear(clip(HEARD)).text == expected


@pytest.mark.proves("M9.6")
def test_an_engine_that_cannot_tell(player: Player, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only words that the documents use are sent without asking the listener."""
    for words, state in {
        "How many lanterns does the night team keep ready?": "heard",
        "How many lanterns does the Knight team keep ready?": "unsure",
        "Does the night team keep 40 lanterns?": "unsure",
        "Does the night team not keep lanterns?": "unsure",
    }.items():
        said = hear.Heard(words, None)
        monkeypatch.setattr(hear.FakeTranscriber, "hear", lambda *_, said=said: said)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
        assert result(player, clip(HEARD)) == {"state": state, "text": words}


@pytest.mark.voices
@pytest.mark.proves("M9.17", "T-SPK-13")
def test_whisper_hears_a_question(monkeypatch: pytest.MonkeyPatch) -> None:
    """Our own voice asks, and it is recorded as a browser does."""
    from api.speech.contract import SAMPLE_RATE, SpeechRequest
    from api.speech.kokoro import KokoroProvider

    monkeypatch.setenv("TRANSCRIBER", "whisper")
    hear.transcriber.cache_clear()
    if not hear.can_hear():
        pytest.skip("make listener")
    sound = b""
    for voice, words in {
        "am_michael": "How many people review every pull request?",
        "af_heart": "What happens when a check has failed?",
        "af_bella": "Can an agent approve a change?",
    }.items():
        samples = KokoroProvider().synthesize(SpeechRequest(words, voice)).samples
        raw = ["-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "pipe:0"]
        command = ["ffmpeg", "-v", "error", *raw, "-f", "webm", "pipe:1"]
        sound = subprocess.run(command, input=samples, capture_output=True, check=True).stdout
        assert hear.hear(sound).text == words
    assert hear.hear(clip(SILENCE)).text == ""
    with pytest.raises(RejectedError):
        hear.hear(sound[:40])
    hear.transcriber.cache_clear()
