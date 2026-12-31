"""The personas, formats and tones that can be chosen."""

import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path

FILE = Path(__file__).with_name("choices.toml")
VOICES = {"host_a": "warm", "host_b": "bright"}


@dataclass(frozen=True)
class Persona:
    label: str
    about: str
    kinds: tuple[str, ...]
    words: str
    asks: str


@dataclass(frozen=True)
class Format:
    label: str
    about: str
    shape: str


@dataclass(frozen=True)
class Tone:
    label: str
    words: str


@dataclass(frozen=True)
class Choices:
    personas: dict[str, Persona]
    formats: dict[str, Format]
    tones: dict[str, Tone]


@cache
def choices() -> Choices:
    found = tomllib.loads(FILE.read_text(encoding="utf-8"))
    return Choices(
        {
            name: Persona(**row | {"kinds": tuple(row["kinds"])})
            for name, row in found["personas"].items()
        },
        {name: Format(**row) for name, row in found["formats"].items()},
        {name: Tone(**row) for name, row in found["tones"].items()},
    )
