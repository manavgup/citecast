"""A second engine by configuration (M4.11), and what the HTTP adapter does when things go wrong."""

import array
import http.server
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from api.speech import audio, settings
from api.speech.contract import (
    BadOutputError,
    NotAllowedError,
    RejectedError,
    SpeechRequest,
    UnavailableError,
)
from api.speech.openai_compatible import OpenAICompatibleProvider
from api.tests import speech_server

ROOT = Path(__file__).resolve().parents[2]
HELLO = SpeechRequest("Hello there.", "am_michael", deadline_ms=1000)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[speech_server.SpeechServer]:
    with speech_server.running("fake") as running:
        monkeypatch.setenv("SPEECH_ADDRESS", running.address)
        monkeypatch.setenv("SPEECH_MODEL", "test-1")
        yield running


def adapter() -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(("am_michael",))


@pytest.mark.proves("T-SPK-05", "M4.11")
def test_no_code_outside_the_adapters_and_settings_names_an_engine() -> None:
    allowed = {
        "api/speech/kokoro.py",
        "api/speech/openai_compatible.py",
        "api/speech/settings.py",
        "api/speech/settings.toml",
        "api/speech/hear.py",  # adapters for listening, with their setting
    }
    # "fake" is also an ordinary word, so only its use as a name counts.
    names = re.compile(r"kokoro|open_?ai|eleven_?labs|misaki|[\"']fake[\"']|FakeProvider", re.I)
    assert all(names.search(name) or name == "fake" for name in settings.ADAPTERS)
    files = [
        file
        for part in ("api", "workers", "web/app", "web/lib", "web/components")
        for file in (ROOT / part).rglob("*")
        if file.suffix in {".py", ".toml", ".json", ".sql", ".ts", ".tsx"}
        and "tests" not in file.parts
        and ".test." not in file.name
        # The language models have adapters of their own.
        and "models" not in file.parts
    ]
    # In Studio, "fake" is the test language model. An engine's name may still not be there.
    engines = re.compile(names.pattern.partition("|[")[0], re.I)
    found = {
        str(file.relative_to(ROOT))
        for file in files
        if (engines if "studio" in file.parts else names).search(file.read_text("utf-8"))
    }
    assert len(files) > 50
    assert found == allowed | {"api/speech/fake.py"}


@pytest.mark.proves("M4.11")
@pytest.mark.parametrize(
    "address",
    [
        "https://api.openai.com",
        "http://8.8.8.8:8880",
        "http://[2001:4860:4860::8888]",
        "http://169.254.169.254",
        "http://[::ffff:8.8.8.8]",
        "http://ours@8.8.8.8",
        "",
    ],
)
def test_a_server_that_is_not_ours_is_commercial_and_is_never_called(
    address: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*_: Any, **__: Any) -> None:
        raise AssertionError("It opened a connection")

    monkeypatch.setattr(socket, "create_connection", never)
    monkeypatch.setenv("SPEECH_ADDRESS", address)
    monkeypatch.setenv("SPEECH_MODEL", "test-1")
    monkeypatch.setenv("SPEECH_PROVIDER", "openai_compatible")
    assert adapter().capabilities().commercial
    with pytest.raises(NotAllowedError):
        adapter().synthesize(HELLO)
    settings.settings.cache_clear()
    settings.provider.cache_clear()
    try:
        with pytest.raises(NotAllowedError, match="commercial"):
            settings.provider()
    finally:
        settings.settings.cache_clear()


@pytest.mark.proves("M4.11")
@pytest.mark.parametrize(
    "number", ["127.0.0.1", "10.1.2.3", "172.31.0.9", "192.168.1.5", "fd00::1"]
)
def test_our_own_network_is_not_commercial(number: str, monkeypatch: pytest.MonkeyPatch) -> None:
    host = f"[{number}]" if ":" in number else number
    monkeypatch.setenv("SPEECH_ADDRESS", f"http://{host}:8880")
    monkeypatch.setenv("SPEECH_MODEL", "test-1")
    assert not adapter().capabilities().commercial


@pytest.mark.proves("M4.11")
def test_a_name_that_starts_to_point_elsewhere_is_refused(
    server: speech_server.SpeechServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours = adapter()
    assert not ours.capabilities().commercial

    def elsewhere(*_: Any, **__: Any) -> list[Any]:
        return [(2, 1, 6, "", ("127.0.0.1", 1)), (2, 1, 6, "", ("8.8.8.8", 1))]

    monkeypatch.setattr(socket, "getaddrinfo", elsewhere)
    with pytest.raises(NotAllowedError):
        ours.synthesize(HELLO)
    assert server.asked == []


@pytest.mark.proves("M4.11")
def test_no_proxy_is_used_and_no_redirect_is_followed(
    server: speech_server.SpeechServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    adapter().synthesize(HELLO)
    assert server.asked == [
        {
            "model": "test-1",
            "input": "Hello there.",
            "voice": "am_michael",
            "response_format": "wav",
            "speed": 1.0,
        }
    ]
    with speech_server.running("fake") as other:
        server.answer = (307, f"{other.address}/v1/audio/speech".encode())
        with pytest.raises(UnavailableError):
            adapter().synthesize(HELLO)
        assert other.asked == []


@pytest.mark.proves("M4.11")
@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ((400, b""), RejectedError),
        ((422, b""), RejectedError),
        ((404, b""), UnavailableError),
        ((429, b""), UnavailableError),
        ((500, b""), UnavailableError),
        ((200, b""), BadOutputError),
        ((200, b"<html>"), BadOutputError),
        ((200, b"RIFF but not a sound"), BadOutputError),
    ],
)
def test_each_answer_is_the_right_kind_of_error(
    server: speech_server.SpeechServer, answer: tuple[int, bytes], error: type[Exception]
) -> None:
    server.answer = answer
    with pytest.raises(error) as raised:
        adapter().synthesize(HELLO)
    assert type(raised.value) is error


@pytest.mark.proves("M4.11")
def test_a_server_that_has_stopped_is_unavailable(server: speech_server.SpeechServer) -> None:
    server.shutdown()
    server.server_close()
    with pytest.raises(UnavailableError):
        adapter().synthesize(HELLO)


@pytest.mark.proves("M4.11")
def test_an_answer_that_arrives_too_slowly_is_ended(monkeypatch: pytest.MonkeyPatch) -> None:
    class Slow(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.send_response(200)
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"RIFF")
                    time.sleep(0.1)
            except OSError:
                pass

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("SPEECH_ADDRESS", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setenv("SPEECH_MODEL", "test-1")
    started = time.monotonic()
    try:
        with pytest.raises(UnavailableError):
            adapter().synthesize(HELLO)
        assert time.monotonic() - started < 3
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.proves("M4.11")
def test_sound_in_another_format_is_changed_to_ours() -> None:
    tone = settings.ADAPTERS["fake"]().synthesize(SpeechRequest("one two three", "low")).samples
    assert audio.from_any_wav(audio.wav(tone)) == tone
    # A server that sends while it speaks does not know the length, and says so with this number.
    streamed = bytearray(audio.wav(tone))
    streamed[4:8] = streamed[40:44] = b"\xff" * 4
    assert audio.from_any_wav(bytes(streamed)) == tone
    twice = array.array("h", (n for n in array.array("h", tone) for _ in range(2))).tobytes()
    faster = bytearray(audio.wav(twice))
    faster[24:28] = (48_000).to_bytes(4, "little")
    faster[28:32] = (96_000).to_bytes(4, "little")
    assert abs(len(audio.from_any_wav(bytes(faster))) - len(tone)) < 100
