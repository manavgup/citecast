"""The one way to ask a model something."""

import logging
import re
import time
from typing import Any

from pydantic import BaseModel, ValidationError

from api.models.contract import BadReplyError, ModelRequest
from api.models.settings import model

log = logging.getLogger(__name__)
FENCE = re.compile(r"\s*```(?:json)?\s*\n(.*)\n\s*```\s*", re.S)


def ask[T: BaseModel](
    task: str, rules: str, data: dict[str, Any], reply: type[T], seconds: float = 600
) -> T:
    """Asks, and checks that the reply has the right shape. It asks once more if it does not.

    `seconds` is for both together.

    `rules` are our own words only. Everything from a document or a person goes in `data`.
    """
    refused = None
    end = time.monotonic() + seconds
    for _ in range(2):
        left = max(1.0, end - time.monotonic())
        request = ModelRequest(task, rules, data, reply.model_json_schema(), left, refused)
        text = model().complete(request)
        fenced = FENCE.fullmatch(text)
        try:
            return reply.model_validate_json(fenced[1] if fenced else text)
        except ValidationError as error:
            refused = (text, _problem(error))
            log.warning("The model's reply to %s had the wrong form.", task)
    raise BadReplyError("The model did not reply in the form that was asked for, twice.")


def _problem(error: ValidationError) -> str:
    """For the model only, which has seen its own reply."""
    first = error.errors(include_input=False, include_url=False)[:5]
    return " ".join(f"{'.'.join(map(str, one['loc'])) or 'reply'}: {one['msg']}." for one in first)
