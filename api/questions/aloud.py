"""How a host says the listener's question, without personal details (ES-10 section 7)."""

import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from api.models.ask import ask
from api.models.contract import ModelError
from api.models.fake import REPLIES
from api.speech.say import CannotSayError, say
from api.writing import prompts
from api.writing.checks import ADDRESS, content

LONGEST = 25  # words
# Seven digits or more, with the marks people write between them.
LONG_NUMBER = re.compile(r"\+?\(?\d(?:[\s().-]{0,2}\d){6,}")
# "AB12345", and also a short account number.
CODE = re.compile(r"\b(?=\w*\d{5})\w+\b")
RUDE = re.compile(
    r"\b(?:\w*fuck\w*|\w*shit\w*|cunts?|bitch\w*|bastards?|assholes?|wankers?)\b", re.I
)
WHOLE_ADDRESS = re.compile(r"\S*(?:@|https?:|www\.)\S*", re.I)
# A question starts with a capital. Any other first word may be a name.
STARTS = frozenset(
    "a about according also am an and are as at based be because before but by can could define"
    " describe did do does during even every explain for from give had has have hello help hey hi"
    " how i if ignore in is it just let list may maybe me must my no not now of ok okay on one or"
    " our please repeat say shall she he should show so summarise summarize tell thank thanks that"
    " the their then there these they this those to under until was we were what whats when where"
    " whether which while who whom whose why will with without would yes you your".split()
)
ALSO_NAMES = frozenset("an may so will".split())


class SayReply(BaseModel):
    question: str


def details(question: str, words: frozenset[str]) -> list[str]:
    """What a host must not say: addresses, long numbers, names that no document has, rude words.

    A name in small letters cannot be told from another word.
    """
    found = [one[0] for one in LONG_NUMBER.finditer(question)]
    found += [one[0] for one in CODE.finditer(question)]
    found += [one[0] for one in WHOLE_ADDRESS.finditer(question)]
    found += [one[0] for one in ADDRESS.finditer(question)]
    found += [one[0] for one in RUDE.finditer(question)]
    known = {word.casefold() for word in words}
    first = True
    for one in re.finditer(r"[^\W\d_]+|[.!?]", question):
        word = one[0]
        if not word[0].isalpha():
            first = True
            continue
        plain = word.casefold()
        capital = word[0].isupper() and len(word) > 1 and plain not in known
        if capital and not (plain in STARTS and (first or plain not in ALSO_NAMES)):
            found.append(word)
        first = False
    return list(dict.fromkeys(found))


def only_uses(text: str, question: str) -> bool:
    """No word that means something, and no number, that the listener did not write."""
    return content(text) <= content(question)


def aloud(
    question: str, words: frozenset[str], pronunciations: Mapping[str, str], seconds: float
) -> str | None:
    """What the host says after "We have a question". None: nothing, and the screen shows it."""
    question = " ".join(question.split())
    leave_out = details(question, words)
    if not leave_out and _can_say(question, pronunciations):
        return question
    data = {"question": question, "leave_out": leave_out}
    try:
        reply = ask("say_question", prompts.SAY_QUESTION, data, SayReply, seconds)
    except ModelError:
        # The answer matters more than how its question is said.
        return None
    short = " ".join(reply.question.split())
    folded = short.casefold()
    parts = {part for one in leave_out for part in re.findall(r"\w+", one.casefold())}
    gone = not details(short, words) and parts.isdisjoint(re.findall(r"\w+", folded))
    if short and gone and only_uses(short, question) and _can_say(short, pronunciations):
        return short
    return None


def _can_say(question: str, pronunciations: Mapping[str, str]) -> bool:
    if len(question.split()) > LONGEST:
        return False
    try:
        say(tuple(question.split()), dict(pronunciations))
    except CannotSayError:
        return False
    return True


def _fake(data: dict[str, Any]) -> dict[str, Any]:
    """Leaves the words out, and stops after a few."""
    text = data["question"]
    for one in sorted(data["leave_out"], key=len, reverse=True):
        text = text.replace(one, "")
    text = re.sub(r"\s+(?=[.,?!])", "", text)
    return {"question": " ".join(text.split()[:LONGEST])}


REPLIES["say_question"] = _fake
