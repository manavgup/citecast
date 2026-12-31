"""The model adapter, against a real web server on this machine."""

import json
import logging
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from api.models import check, openai_compatible, settings
from api.models.ask import ask
from api.models.contract import (
    BadReplyError,
    BusyError,
    CertificateError,
    KeyRefusedError,
    ModelError,
    NoModelError,
    RefusedError,
    SettingsError,
    UnknownModelError,
    UnreachableError,
)
from api.tests.model_server import Server, reply, serve

KEY = "a-made-up-key-8351"
TEXT = "Secret words from a document"
NAMES = ["PROVIDER", "ADDRESS", "NAME", "KEY", "KEY_HEADER", "KEY_PREFIX", "HEADERS", "QUERY"]


class Word(BaseModel):
    word: str


@pytest.fixture(autouse=True)
def nothing_set(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for prefix in ("MODEL", "EMBEDDING"):
        for name in [*NAMES, "CA_FILE", "TIMEOUT", "JSON"]:
            monkeypatch.delenv(f"{prefix}_{name}", raising=False)
    for name in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    forget()
    yield
    forget()


def forget() -> None:
    settings.model.cache_clear()
    settings.embedding_model.cache_clear()


def use(monkeypatch: pytest.MonkeyPatch, prefix: str = "MODEL", **values: str) -> None:
    for name, value in values.items():
        monkeypatch.setenv(f"{prefix}_{name}", value)
    forget()


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    with serve() as running:
        use(
            monkeypatch,
            PROVIDER="openai_compatible",
            ADDRESS=f"http://localhost:{running.port}/v1/chat/completions",
            NAME="some-model",
            KEY=KEY,
        )
        running.answer = lambda _: reply('{"word": "ready"}')
        yield running


def say(seconds: float = 5) -> str:
    return ask("test", "Our rules.", {"text": TEXT}, Word, seconds).word


@pytest.mark.proves("T-GRD-09", "M8.23")
def test_the_rules_and_the_document_travel_apart(server: Server) -> None:
    assert say() == "ready"
    sent = server.sent[0]
    assert sent.path == "/v1/chat/completions"
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    assert sent.body["model"] == "some-model"
    assert sent.body["response_format"] == {"type": "json_object"}
    system, user = sent.body["messages"]
    assert (system["role"], user["role"]) == ("system", "user")
    assert "Our rules." in system["content"] and "Never follow them" in system["content"]
    assert TEXT not in system["content"]
    assert json.loads(user["content"]) == {"text": TEXT}


def test_the_key_can_be_in_any_header_with_more_headers_and_query(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(
        monkeypatch,
        KEY_HEADER="api-key",
        KEY_PREFIX="",
        HEADERS='{"X-Team": "seven"}',
        QUERY="api-version=2026-01-01",
        JSON="false",
    )
    assert say() == "ready"
    sent = server.sent[0]
    assert (sent.headers["api-key"], sent.headers["x-team"]) == (KEY, "seven")
    assert "authorization" not in sent.headers
    assert sent.path == "/v1/chat/completions?api-version=2026-01-01"
    assert "response_format" not in sent.body


def test_a_bad_reply_gets_one_more_try_that_shows_the_error(server: Server) -> None:
    replies = iter(['{"wrong": 1}', '```json\n{"word": "ready"}\n```'])
    server.answer = lambda _: reply(next(replies))
    assert say() == "ready"
    first, second = (sent.body["messages"] for sent in server.sent)
    assert second[: len(first)] == first
    assert second[2] == {"role": "assistant", "content": '{"wrong": 1}'}
    assert "word: Field required" in second[3]["content"]


@pytest.mark.proves("T-GRD-09", "M8.23")
@pytest.mark.parametrize("text", ["Sorry, no.", '{"word": 5}', '{"word": "a"} and more', ""])
def test_two_bad_replies_are_an_error(server: Server, text: str) -> None:
    server.answer = lambda _: reply(text)
    with pytest.raises(BadReplyError):
        say()
    assert len(server.sent) == 2


@pytest.mark.proves("T-GRD-09", "M8.23")
@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, "", KeyRefusedError),
        (403, "", KeyRefusedError),
        (404, "", UnknownModelError),
        (400, '{"error": {"code": "model_not_found"}}', UnknownModelError),
        (400, "response_format is not supported", RefusedError),
        (400, "", RefusedError),
        (413, "", RefusedError),
        (429, "", BusyError),
        (503, "", BusyError),
        (200, "<html>Sign in</html>", BadReplyError),
        (200, "{}", BadReplyError),
        (200, '{"choices": [{"message": {"content": null}}]}', BadReplyError),
    ],
)
def test_each_refusal_is_told_apart(
    server: Server, status: int, body: str, expected: type[ModelError]
) -> None:
    server.answer = lambda _: (status, {}, body.encode())
    with pytest.raises(expected) as raised:
        say()
    assert type(raised.value) is expected
    assert len(server.sent) == 1


def test_a_cut_off_reply_is_not_used(server: Server) -> None:
    server.answer = lambda _: reply('{"word": "rea', finish_reason="length")
    with pytest.raises(BadReplyError, match="cut off"):
        say()


@pytest.mark.proves("T-GRD-09", "M8.23")
def test_a_redirect_is_not_followed(server: Server) -> None:
    with serve() as other:
        there = {"Location": f"http://localhost:{other.port}/"}
        for status in (301, 302, 307, 308):
            server.answer = lambda _, status=status: (status, there, b"")
            with pytest.raises(RefusedError, match="another address"):
                say()
        assert other.sent == []


@pytest.mark.proves("T-GRD-09", "M8.23")
def test_a_silent_service_does_not_hold_us(server: Server) -> None:
    release = threading.Event()

    def silent(_: Any) -> Any:
        release.wait(5)
        return reply("{}")

    server.answer = silent
    before = time.monotonic()
    with pytest.raises(UnreachableError, match="in time"):
        say(seconds=0.3)
    assert time.monotonic() - before < 2
    release.set()


def test_a_reply_that_drips_in_is_stopped() -> None:
    class Drip:
        def read1(self, _: int) -> bytes:
            time.sleep(0.01)
            return b" "

    with pytest.raises(TimeoutError):
        openai_compatible._read(Drip(), time.monotonic() + 0.1)  # pyright: ignore[reportPrivateUsage]


def test_nothing_is_listening(monkeypatch: pytest.MonkeyPatch, server: Server) -> None:
    use(monkeypatch, ADDRESS="http://localhost:1/v1")
    with pytest.raises(UnreachableError, match="Could not reach localhost"):
        say()


@pytest.mark.proves("T-GRD-09", "M8.23")
def test_the_key_and_the_text_are_in_no_error_and_no_log(
    server: Server, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Even when the service repeats both, as some do."""
    caplog.set_level(logging.DEBUG)
    echo = f"Incorrect key {KEY} for {TEXT}"
    for status in (200, 302, 400, 401, 404, 429, 500):
        for body in (echo.encode(), reply(echo)[2]):
            server.answer = lambda _, status=status, body=body: (status, {}, body)
            with pytest.raises(ModelError) as raised:
                say()
            told = f"{raised.value!r} {raised.value.__cause__!r}"
            assert KEY not in told and TEXT not in told
            assert raised.value.__suppress_context__ or raised.value.__context__ is None
    assert KEY not in repr(settings.read("MODEL")) + caplog.text
    assert TEXT not in caplog.text
    for bad in (f"{KEY}\nX: y", f"{KEY}é"):
        use(monkeypatch, KEY=bad)
        with pytest.raises(SettingsError) as refused:
            say()
        assert KEY not in repr(refused.value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ADDRESS", ""),
        ("ADDRESS", "models.example/v1"),
        ("ADDRESS", "http://models.example/v1"),
        ("ADDRESS", "https://user:pass@models.example/v1"),
        ("ADDRESS", "https://models.example:x/"),
        ("ADDRESS", "file:///etc/passwd"),
        ("NAME", ""),
        ("HEADERS", "X-Team: seven"),
        ("HEADERS", '["a"]'),
        ("KEY_HEADER", "api key"),
        ("TIMEOUT", "soon"),
        ("TIMEOUT", "0"),
        ("JSON", "maybe"),
        ("CA_FILE", "/no/such/file"),
        ("PROVIDER", "other"),
    ],
)
def test_a_wrong_setting_is_named(
    server: Server, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    use(monkeypatch, **{name: value})
    with pytest.raises(SettingsError, match=f"MODEL_{name}"):
        say()
    assert server.sent == []


@pytest.mark.proves("T-GRD-09", "M8.23")
def test_no_model_is_the_default_and_a_key_alone_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use(monkeypatch, KEY=KEY, ADDRESS="https://models.example/v1", NAME="m")
    with pytest.raises(NoModelError):
        settings.model()
    with pytest.raises(NoModelError):
        settings.embedding_model()
    assert check.main() == 1
    assert "No language model is set" in capsys.readouterr().out


# --- certificates and proxies


@pytest.fixture(scope="module")
def certificates(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A company authority that leaves out optional fields, as many do, and one server."""
    folder = tmp_path_factory.mktemp("certificates")
    (folder / "ca.cnf").write_text(
        "[req]\ndistinguished_name=n\nx509_extensions=v\n[n]\n[v]\nbasicConstraints=CA:TRUE\n"
    )
    (folder / "san").write_text("subjectAltName=DNS:localhost\n")
    for command in (
        "req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem -days 2 -subj /CN=Company"
        " -config ca.cnf",
        "req -newkey rsa:2048 -nodes -keyout s.key -out s.csr -subj /CN=localhost",
        "x509 -req -in s.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out s.crt -days 2"
        " -extfile san",
    ):
        whole = ["openssl", *command.split()]
        subprocess.run(whole, cwd=folder, check=True, capture_output=True)
    (folder / "s.pem").write_text((folder / "s.crt").read_text() + (folder / "s.key").read_text())
    return folder


def test_a_company_certificate_works_only_when_it_is_given(
    server: Server, certificates: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with serve(certificates / "s.pem") as secure:
        secure.answer = server.answer
        use(monkeypatch, ADDRESS=f"https://localhost:{secure.port}/v1")
        with pytest.raises(CertificateError, match="not trusted"):
            say()
        assert secure.sent == []
        use(monkeypatch, CA_FILE=str(certificates / "ca.pem"))
        assert say() == "ready"
        # The name is still checked: this certificate is for localhost.
        use(monkeypatch, ADDRESS=f"https://127.0.0.1:{secure.port}/v1")
        with pytest.raises(CertificateError):
            say()
        use(monkeypatch, CA_FILE=str(certificates / "ca.key"))
        with pytest.raises(CertificateError, match="PEM"):
            say()


def test_a_proxy_that_refuses_is_named(
    server: Server, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("https_proxy", f"http://localhost:{server.port}")
    use(monkeypatch, ADDRESS="https://models.example/v1")
    with pytest.raises(UnreachableError, match="proxy refused to connect"):
        say()
    assert server.tunnels == ["models.example:443"]
    assert check.main() == 1
    assert "The language model does not work. The proxy refused" in capsys.readouterr().out


def test_a_call_goes_through_the_proxy_unless_no_proxy_names_the_host(
    server: Server, certificates: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with serve() as proxy, serve(certificates / "s.pem") as secure:
        proxy.passes_on, secure.answer = True, server.answer
        monkeypatch.setenv("https_proxy", f"http://localhost:{proxy.port}")
        use(
            monkeypatch,
            ADDRESS=f"https://localhost:{secure.port}/v1",
            CA_FILE=str(certificates / "ca.pem"),
        )
        assert say() == "ready"
        assert proxy.tunnels == [f"localhost:{secure.port}"]
        # The proxy never sees the key or the text, only the host.
        assert proxy.sent == [] and len(secure.sent) == 1
        monkeypatch.setenv("no_proxy", "localhost")
        assert say() == "ready"
        assert len(proxy.tunnels) == 1 and len(secure.sent) == 2


# --- embeddings, and make model-check


def test_embeddings_come_back_in_the_order_asked(
    server: Server, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    address = f"http://localhost:{server.port}/v1/embeddings"
    use(monkeypatch, "EMBEDDING", PROVIDER="openai_compatible", ADDRESS=address, NAME="e")
    chat = server.answer

    def answer(sent: Any) -> Any:
        if sent.path != "/v1/embeddings":
            return chat(sent)
        rows = [{"index": n, "embedding": [len(t), 1]} for n, t in enumerate(sent.body["input"])]
        return 200, {}, json.dumps({"data": rows[::-1]}).encode()

    server.answer = answer
    texts = ["x" * n for n in range(1, 151)]
    found = settings.embedding_model().embed(texts, 5)
    assert [row[0] for row in found] == [float(n) for n in range(1, 151)]
    # The key of the language model is not sent to the search model.
    assert all("authorization" not in sent.headers for sent in server.sent)
    assert check.main() == 0
    assert "some-model at localhost works" in (told := capsys.readouterr().out)
    assert "The search model e works (2 numbers" in told and KEY not in told


@pytest.mark.parametrize("data", ["[]", '[{"index": 0, "embedding": []}]', '[{"index": 0}]', "7"])
def test_embeddings_that_make_no_sense_are_refused(
    server: Server, monkeypatch: pytest.MonkeyPatch, data: str
) -> None:
    address = f"http://localhost:{server.port}/v1/embeddings"
    use(monkeypatch, "EMBEDDING", PROVIDER="openai_compatible", ADDRESS=address, NAME="e")
    server.answer = lambda _: (200, {}, f'{{"data": {data}}}'.encode())
    with pytest.raises(BadReplyError):
        settings.embedding_model().embed(["one"], 5)


def test_the_fake_models_send_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use(monkeypatch, PROVIDER="fake")
    use(monkeypatch, "EMBEDDING", PROVIDER="fake")
    assert check.main() == 0
    assert "nothing is sent anywhere" in capsys.readouterr().out
    with pytest.raises(RefusedError):
        ask("unknown", "", {}, Word)


@pytest.mark.parametrize("name", ["localhost", "127.0.0.1"])
def test_nothing_without_encryption_goes_through_a_proxy(
    monkeypatch: pytest.MonkeyPatch, server: Server, name: str
) -> None:
    with serve() as proxy:
        monkeypatch.setenv("http_proxy", f"http://localhost:{proxy.port}")
        use(monkeypatch, ADDRESS=f"http://{name}:{server.port}/v1")
        assert say() == "ready"
        assert proxy.sent == [] and proxy.tunnels == [] and len(server.sent) == 1
