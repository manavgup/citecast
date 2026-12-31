"""Canned replies in place of a model, for tests and for a run without one.

It shows that the parts fit together. It says nothing about how good a real model's replies are.
"""

import hashlib
import json
import math
import re
from collections.abc import Callable
from typing import Any

from api.models.contract import About, ModelRequest, RefusedError

# One canned reply for each task, made from the request's data. The code that defines a task adds
# its own reply here, and a test can replace one.
REPLIES: dict[str, Callable[[dict[str, Any]], Any]] = {
    "connection": lambda data: {"word": data["word"]},
}


class FakeModel:
    def about(self) -> About:
        return About("fake", "canned replies", "", test=True)

    def complete(self, request: ModelRequest) -> str:
        if request.task not in REPLIES:
            raise RefusedError(f"The fake model has no reply for {request.task}.")
        reply = REPLIES[request.task](request.data)
        return reply if isinstance(reply, str) else json.dumps(reply)


class FakeEmbeddings:
    """Texts that share words are close together. It knows nothing about meaning."""

    SIZE = 256

    def about(self) -> About:
        return About("fake", "shared words", "")

    def embed(self, texts: list[str], seconds: float) -> list[list[float]]:
        return [self._row(text) for text in texts]

    def _row(self, text: str) -> list[float]:
        row = [0.0] * self.SIZE
        for word in re.findall(r"\w+", text.casefold()):
            row[hashlib.sha256(word.encode()).digest()[0]] += 1
        length = math.sqrt(sum(number * number for number in row)) or 1
        return [number / length for number in row]
