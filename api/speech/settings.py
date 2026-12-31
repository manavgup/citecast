"""Which engine speaks, with which voices. The only place besides an adapter that names one."""

import os
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from api.speech.contract import NotAllowedError, RejectedError, SpeechProvider
from api.speech.fake import FakeProvider
from api.speech.kokoro import KokoroProvider
from api.speech.openai_compatible import OpenAICompatibleProvider

FILE = Path(__file__).with_name("settings.toml")


def _server() -> SpeechProvider:
    offered = read(raw(), "openai_compatible").voices
    return OpenAICompatibleProvider(tuple(offered.values()))


ADAPTERS: dict[str, Callable[[], SpeechProvider]] = {
    "fake": FakeProvider,
    "kokoro": KokoroProvider,
    "openai_compatible": _server,
}


@dataclass(frozen=True)
class Settings:
    provider: str
    voices: dict[str, str]  # our name for a voice, then the engine's
    labels: dict[str, str]
    pronunciations: dict[str, str]
    words_a_minute: int = 150
    fallback: str | None = None  # another engine, only if an administrator names one

    def voice(self, name: str) -> str:
        if name not in self.voices:
            raise RejectedError("This voice is not offered.")
        return self.voices[name]


def read(found: dict[str, Any], provider: str | None, fallback: str | None = None) -> Settings:
    provider = provider or found["provider"]
    if provider not in ADAPTERS:
        raise ValueError(f"Unknown speech provider: {provider}")
    offered = {name: row for name, row in found["voices"].items() if provider in row}
    if any(not row.get("licence") for row in offered.values()):
        raise ValueError("A voice has no licence record.")
    voices: dict[str, str] = {name: row[provider] for name, row in offered.items()}
    if any(len(word.split()) != 1 for word in found["pronunciations"]):
        raise ValueError("A pronunciation is for one word.")
    if len(set(voices.values())) != len(voices):
        raise ValueError("Two voices would sound the same.")
    labels = {name: row["label"] for name, row in offered.items()}
    rate = found.get("words_a_minute", {}).get(provider, 150)
    if fallback:
        if fallback == provider:
            raise ValueError("The fallback must be another engine.")
        if missing := voices.keys() - read(found, fallback).voices.keys():
            raise ValueError(f"The fallback has no voice for {sorted(missing)}")
    return Settings(provider, voices, labels, found["pronunciations"], rate, fallback)


def raw() -> dict[str, Any]:
    return tomllib.loads(FILE.read_text(encoding="utf-8"))


@cache
def settings(fallback: bool = False) -> Settings:
    """The engine in use, or the fallback with its own names for the same voices."""
    found = raw()
    name = os.environ.get("SPEECH_FALLBACK") or found.get("fallback")
    if not fallback:
        return read(found, os.environ.get("SPEECH_PROVIDER"), name)
    if not name:
        raise NotAllowedError("No fallback is set.")
    return read(found, name)


@cache
def provider(fallback: bool = False) -> SpeechProvider:
    chosen = ADAPTERS[settings(fallback).provider]()
    if chosen.capabilities().commercial:
        raise NotAllowedError("A commercial provider is not allowed.")
    return chosen
