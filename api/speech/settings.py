"""Which engine speaks, with which voices. The only place besides an adapter that names one."""

import logging
import os
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from api.speech.contract import RejectedError, SpeechProvider
from api.speech.fake import FakeProvider
from api.speech.kokoro import KokoroProvider

FILE = Path(__file__).with_name("settings.toml")
ADAPTERS: dict[str, Callable[[], SpeechProvider]] = {
    "fake": FakeProvider,
    "kokoro": KokoroProvider,
}
# A key in the environment does nothing by itself (ES-03 section 7).
COMMERCIAL_KEYS = ("SPEECH_API_KEY", "SPEECH_KEY", "OPENAI_API_KEY", "ELEVENLABS_API_KEY")

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    provider: str
    fallback: str | None
    allow_commercial: bool
    voices: dict[str, str]  # our name for a voice, then the engine's
    fallback_voices: dict[str, str]
    labels: dict[str, str]
    pronunciations: dict[str, str]

    def voice(self, name: str, engine: str | None = None) -> str:
        mapping = self.voices if engine in (None, self.provider) else self.fallback_voices
        if name not in mapping:
            raise RejectedError("This voice is not offered.")
        return mapping[name]


def _fallback_name(found: dict[str, Any]) -> str | None:
    chosen = found.get("fallback")
    if chosen in (None, "", "null"):
        return None
    return str(chosen)


def read(found: dict[str, Any], provider: str | None) -> Settings:
    provider = provider or found["provider"]
    if provider not in ADAPTERS:
        raise ValueError(f"Unknown speech provider: {provider}")
    fallback = _fallback_name(found)
    if fallback is not None:
        if fallback not in ADAPTERS:
            raise ValueError(f"Unknown speech provider: {fallback}")
        if fallback == provider:
            raise ValueError("The fallback must be a different provider.")
    offered = {name: row for name, row in found["voices"].items() if provider in row}
    if any(not row.get("licence") for row in offered.values()):
        raise ValueError("A voice has no licence record.")
    voices: dict[str, str] = {name: row[provider] for name, row in offered.items()}
    fallback_voices: dict[str, str] = {}
    if fallback is not None:
        if any(fallback not in row for row in offered.values()):
            raise ValueError("A voice has no mapping for the fallback.")
        fallback_voices = {name: row[fallback] for name, row in offered.items()}
        if len(set(fallback_voices.values())) != len(fallback_voices):
            raise ValueError("Two voices would sound the same.")
    if any(len(word.split()) != 1 for word in found["pronunciations"]):
        raise ValueError("A pronunciation is for one word.")
    if len(set(voices.values())) != len(voices):
        raise ValueError("Two voices would sound the same.")
    labels = {name: row["label"] for name, row in offered.items()}
    allow_commercial = bool(found.get("allow_commercial", False))
    if allow_commercial:
        log.warning("An administrator allowed a commercial speech provider.")
    return Settings(
        provider,
        fallback,
        allow_commercial,
        voices,
        fallback_voices,
        labels,
        found["pronunciations"],
    )


def raw() -> dict[str, Any]:
    return tomllib.loads(FILE.read_text(encoding="utf-8"))


@cache
def settings() -> Settings:
    found = raw()
    if "SPEECH_FALLBACK" in os.environ:
        found = found | {"fallback": os.environ["SPEECH_FALLBACK"]}
    return read(found, os.environ.get("SPEECH_PROVIDER"))


def key_present() -> bool:
    return any(os.environ.get(name) for name in COMMERCIAL_KEYS)


def commercial_allowed(name: str) -> bool:
    """All three must be true: the flag, the name, and a key (ES-03 section 7)."""
    known = settings()
    named = name in {known.provider, known.fallback}
    return known.allow_commercial and named and key_present()


def _load(name: str) -> SpeechProvider:
    chosen = ADAPTERS[name]()
    if chosen.capabilities().commercial and not commercial_allowed(name):
        raise ValueError("A commercial provider is not allowed.")
    return chosen


@cache
def provider() -> SpeechProvider:
    return _load(settings().provider)


@cache
def fallback_provider() -> SpeechProvider | None:
    """The fallback engine, or none. A commercial fallback that is not fully allowed is ignored."""
    name = settings().fallback
    if name is None:
        return None
    chosen = ADAPTERS[name]()
    if chosen.capabilities().commercial and not commercial_allowed(name):
        # SPK-004: a key, or a name on its own, never switches the engine.
        return None
    return chosen
