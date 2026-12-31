"""Answers one question in a real worker process that ends itself at a named step (T-BRN-03).

python -m api.tests.stop_at <step>
"""

import os
import sys
from collections.abc import Callable
from typing import Any

from api.database import engine
from api.playback import questions
from api.speech import renders
from api.storage import LocalStore
from workers import queue
from workers.main import HANDLERS

# Each step of ES-02 section 7.3, and the function that starts or ends it.
STEPS: dict[str, tuple[Any, str, bool]] = {
    "before the audio is stored": (LocalStore, "put", False),
    "after the audio is stored": (LocalStore, "put", True),
    "before the render is registered": (renders, "_save", False),
    "after the render is registered": (renders, "_save", True),
    "1 and 2, the branch is locked": (questions, "without_audio", False),
    "3, the audio was checked": (questions, "without_audio", True),
    "4, the place was found": (questions, "save_items", False),
    "6, the items were added": (questions, "save_items", True),
    "7, the question was moved": (questions, "add_event", False),
    "7, the event was written": (questions, "add_event", True),
    "after the commit": (queue, "_finish", True),
}


def stop(what: Callable[..., Any], after: bool) -> Callable[..., Any]:
    def stopping(*arguments: Any, **named: Any) -> Any:
        if after:
            what(*arguments, **named)
        print("stopped", flush=True)
        os._exit(9)

    return stopping


if __name__ == "__main__":
    if sys.argv[1] != "never":
        place, name, after = STEPS[sys.argv[1]]
        setattr(place, name, stop(getattr(place, name), after))
    queue.work_once(engine(), "live", HANDLERS["live"], hold=0.5)
