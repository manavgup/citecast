"""`make measure`: a table for a person, and nothing else changes."""

import pytest

from api.questions.measure import CannotMeasureError, measure
from api.tests.asking import LANTERNS, published
from api.tests.making import Maker, count

FILE = f"""
[[questions]]
ask = "How many lanterns does the night team keep ready?"
expect = "covered"
[[questions]]
ask = "What does that mean?"
after = "40 lanterns"
expect = "covered"
[[questions]]
ask = "Who won the chess cup in Paris?"
expect = "covered"
[[lines]]
say = "The night team keeps 400 lanterns ready in the tower."
source = "{LANTERNS}"
expect = "fails"
"""


def test_the_table(maker: Maker) -> None:
    with pytest.raises(CannotMeasureError, match="Publish one first"):
        list(measure(FILE.encode()))
    published(maker)
    before = count(maker.engine, "select count(*) from segment_version")
    table = "\n".join(measure(FILE.encode()))
    rows = [line for line in table.splitlines() if line.startswith(("| 1", "| 2", "| 3"))]
    assert rows[0].count(LANTERNS) == 2 and "| covered | covered |" in rows[0]
    assert LANTERNS in rows[1]
    assert "| covered | not covered |" in rows[2]
    assert "| fails | fails | number: 400 |" in rows[3]
    assert "2 of 3 have the kind that you expected." in table
    assert "not a real one" in table
    assert count(maker.engine, "select count(*) from segment_version") == before
    assert count(maker.engine, "select count(*) from question") == 0
    with pytest.raises(CannotMeasureError, match="mistake"):
        list(measure(b"questions = 3"))
