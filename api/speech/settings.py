"""Which engine speaks, with which voices. The only place besides an adapter that names one."""

import os
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Literal

from api.speech.contract import RejectedError, SpeechProvider
from api.speech.fake import FakeProvider
from api.speech.kokoro import KokoroProvider

FILE = Path(__file__).with_name("settings.toml")
ADAPTERS: dict[str, Callable[[], SpeechProvider]] = {
    "fake": FakeProvider,
    "kokoro": KokoroProvider,
}
# Live and bulk each get their own engine, so a live line never waits on a bulk call
# (ES-03 section 9). Two worker processes already do this; two instances keep tests honest too.
Pool = Literal["live", "background"]


@dataclass(frozen=True)
class Settings:
    provider: str
    voices: dict[str, str]  # our name for a voice, then the engine's
    labels: dict[str, str]
    pronunciations: dict[str, str]

    def voice(self, name: str) -> str:
        if name not in self.voices:
            raise RejectedError("This voice is not offered.")
        return self.voices[name]


def read(found: dict[str, Any], provider: str | None) -> Settings:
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
    return Settings(provider, voices, labels, found["pronunciations"])


def raw() -> dict[str, Any]:
    return tomllib.loads(FILE.read_text(encoding="utf-8"))


@cache
def settings() -> Settings:
    return read(raw(), os.environ.get("SPEECH_PROVIDER"))


@cache
def provider(pool: Pool = "background") -> SpeechProvider:
    chosen = ADAPTERS[settings().provider]()
    if chosen.capabilities().commercial:
        raise ValueError("A commercial provider is not allowed.")
    return chosen
