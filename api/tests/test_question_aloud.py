"""T-PLY-20: a host says the listener's question aloud, live and on replay."""

import pytest

from api.tests.listening import Player

SHORT = "What is a standard change?"
LONG = (
    "I have read the policy twice and I am still unsure, so could you tell me "
    "what counts as a standard change and what has to be true before it is one?"
)
MISSPELLED = "What counts as a standrd change?"
NAMED = "Priya wants to know what counts as a standard change?"


def acknowledgements(player: Player) -> list[str]:
    return [
        line.removeprefix("acknowledgement: ")
        for line in player.spoken()
        if line.startswith("acknowledgement: ")
    ]


@pytest.mark.proves("T-PLY-20", "PLY-022", "M6.8")
@pytest.mark.parametrize("words", [SHORT, LONG, MISSPELLED, NAMED])
def test_a_host_says_the_question_aloud_before_the_answer_and_on_replay(
    player: Player, words: str
) -> None:
    asked = player.ask_and_wait(words, player.place(1))
    assert asked["state"] == "inserted"
    assert asked["text"] == words
    said = acknowledgements(player)
    assert said[0] == "We have a question."
    assert len(said) == 2
    spoken = said[1]
    assert spoken
    # Said once in the copy, before the answer.
    assert player.spoken().index(f"acknowledgement: {spoken}") < next(
        n for n, line in enumerate(player.spoken()) if line.startswith("answer: ")
    )
    assert player.spoken().count(f"acknowledgement: {spoken}") == 1
    # Replay reads the same playlist, so the host says it again.
    player.load()
    assert acknowledgements(player) == said
    # The stored question is the original text, not the host's version.
    assert asked["text"] == words
    if words == SHORT:
        assert spoken == SHORT
    if words == LONG:
        assert spoken != words
        assert "standard change" in spoken.casefold()
    if words == NAMED:
        assert "Priya" not in spoken
        assert "standard change" in spoken.casefold()
    if words == MISSPELLED:
        assert "standrd" not in spoken.casefold()
        assert "standard change" in spoken.casefold()
