"""Which models are used, and where. Everything comes from the environment (see .env.example).

A key goes only to its own address. Nothing here falls back to another address or model.
"""

import json
import os
from collections.abc import Callable
from functools import cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from api.models.contract import EmbeddingModel, Model, NoModelError, SettingsError
from api.models.fake import FakeEmbeddings, FakeModel
from api.models.openai_compatible import ChatModel, Embeddings, Service

# The fake models need this as well, so that nobody gets canned text by mistake.
TEST_ONLY = "ALLOW_TEST_MODEL"
Prefix = Literal["MODEL", "EMBEDDING"]
# A key may travel without encryption only if it does not leave the machine.
OWN_MACHINE = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}


def read(prefix: Prefix) -> Service:
    """Checks each setting here, because the web library's own errors repeat the value."""

    def value(name: str, default: str = "") -> str:
        return os.environ.get(f"{prefix}_{name}", "").strip() or default

    def bad(name: str, why: str) -> SettingsError:
        return SettingsError(f"{prefix}_{name} {why}.")

    try:
        parts = urlsplit(value("ADDRESS"))
        host = parts.hostname or ""
        _ = parts.port
    except ValueError:
        raise bad("ADDRESS", "is not a web address") from None
    if not host or parts.scheme not in ("http", "https") or parts.username:
        raise bad("ADDRESS", "must be the full address, starting with https://")
    if parts.scheme == "http" and host not in OWN_MACHINE:
        raise bad("ADDRESS", "must start with https://, or the key and text could be read")
    if not value("NAME"):
        raise bad("NAME", "is missing")
    return Service(
        address=urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                parts.path,
                urlencode(parse_qsl(parts.query) + parse_qsl(value("QUERY"))),
                "",
            )
        ),
        host=host,
        model=value("NAME"),
        headers=_headers(prefix, value("HEADERS"), value("KEY"), value("KEY_HEADER")),
        ca_file=_file(value("CA_FILE"), bad),
        seconds=_seconds(value("TIMEOUT", "60"), bad),
        json_output=_yes(value("JSON", "true"), bad),
    )


def _headers(prefix: Prefix, extra: str, key: str, key_header: str) -> dict[str, str]:
    try:
        headers = {str(name): str(text) for name, text in json.loads(extra or "{}").items()}
    except (ValueError, AttributeError):
        raise SettingsError(f'{prefix}_HEADERS must look like {{"Name": "value"}}.') from None
    if key:
        # "Bearer" unless it is set. Set to nothing, the key is sent alone.
        word = os.environ.get(f"{prefix}_KEY_PREFIX", "Bearer").strip()
        headers[key_header or "Authorization"] = f"{word} {key}".strip()
    for name, text in headers.items():
        letters = name.replace("-", "").replace("_", "")
        if not (name.isascii() and letters.isalnum() and text.isascii() and text.isprintable()):
            raise SettingsError(
                f"{prefix}_KEY, {prefix}_KEY_HEADER or {prefix}_HEADERS has a character that"
                " cannot be sent."
            )
    return headers


Bad = Callable[[str, str], SettingsError]


def _file(path: str, bad: Bad) -> str:
    if path and not os.path.isfile(path):
        raise bad("CA_FILE", "names a file that does not exist")
    return path


def _seconds(text: str, bad: Bad) -> float:
    try:
        seconds = float(text)
    except ValueError:
        seconds = 0
    if not 1 <= seconds <= 600:
        raise bad("TIMEOUT", "must be from 1 to 600 seconds")
    return seconds


def _yes(text: str, bad: Bad) -> bool:
    if text.lower() not in ("true", "false"):
        raise bad("JSON", "must be true or false")
    return text.lower() == "true"


def _choose[T](prefix: Prefix, adapters: dict[str, Callable[[], T]]) -> T:
    chosen = os.environ.get(f"{prefix}_PROVIDER", "").strip() or "none"
    if chosen == "none":
        raise NoModelError("No language model is set.")
    if chosen not in adapters:
        raise SettingsError(f"{prefix}_PROVIDER must be none or openai_compatible.")
    if chosen == "fake" and os.environ.get(TEST_ONLY, "").strip() != "yes":
        raise SettingsError(
            f"{prefix}_PROVIDER is fake, which is for tests only. Set openai_compatible."
        )
    return adapters[chosen]()


@cache
def model() -> Model:
    adapters: dict[str, Callable[[], Model]] = {
        "fake": FakeModel,
        "openai_compatible": lambda: ChatModel(read("MODEL")),
    }
    return _choose("MODEL", adapters)


@cache
def embedding_model() -> EmbeddingModel:
    adapters: dict[str, Callable[[], EmbeddingModel]] = {
        "fake": FakeEmbeddings,
        "openai_compatible": lambda: Embeddings(read("EMBEDDING")),
    }
    return _choose("EMBEDDING", adapters)
