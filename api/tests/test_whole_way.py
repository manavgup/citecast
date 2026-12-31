"""A short podcast the whole way, with real worker processes that are killed on the way."""

import pytest
from sqlalchemy import Engine

from api.models import settings as models
from api.tests.api_client import client
from api.tests.making import Maker
from api.tests.whole_way import journey


@pytest.mark.proves("T-EPI-08", "M8.38")
def test_from_a_document_to_the_player(studio: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_PROVIDER", "fake")
    models.model.cache_clear()
    log: list[str] = []
    journey(Maker(client("ana"), studio), 120, 9, log.append, kill=True)
    models.model.cache_clear()
    assert sum("Killed" in line for line in log) == 3
