"""Checks a line before it is spoken: in code, then by a second model call (ES-05 sections 5, 6).

The script and the live answers use the same checks. IDs are short names that the caller chose.
These checks lower the number of unsupported statements. They do not prove that there are none.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel

from api.documents.passages import SENTENCE_END
from api.models.ask import ask
from api.models.fake import REPLIES
from api.speech.say import CannotSayError, say
from api.writing.facts import known_names, names, numbers, words_of, wrong_numbers
from api.writing.quotes import locate

Code = Literal[
    "no_source",
    "number",
    "name",
    "address",
    "condition",
    "cannot_say",
    "support",
    "states_fact",
]
MEANING: dict[str, str] = {
    "no_source": "It states something without a source, or cites a source that was not offered.",
    "number": "This number, amount or date is not in the cited passage.",
    "name": "This name is not in the cited passage or in the document's name.",
    "address": "Hosts never read an address aloud. Say what it is instead.",
    "condition": "The line leaves out this condition of its source, and so hides it.",
    "cannot_say": "The voice cannot read this without guessing. Write it another way.",
    "support": "The cited passage does not support this sentence.",
    "negative": "The quote says not, never or without, and the sentence does not say so.",
    "not_needed": "The line leaves out this condition of its source. Say it.",
    "states_fact": "This sentence states a fact but cites no source.",
}
STRONG = re.compile(
    r"\b(must|shall|never|always|required|prohibited|forbidden|may not|cannot|do not|does not"
    r"|at least|at most|only if|only when|unless)\b",
    re.I,
)
ADDRESS = re.compile(
    r"https?:|www\.|[\w.+-]+@[\w-]+\.\w|\b[\w-]+\.(?:com|org|net|gov|edu|io|ai|ca|uk|co|dev)\b",
    re.I,
)
NEGATIVE = re.compile(r"\b(not|never|no|nor|without|cannot)\b|n['’]t\b", re.I)
MODAL = re.compile(r"\b(must|may|should|shall|will|can)(?:\s+(not|never))?\b", re.I)
# Words that say nothing about which condition is meant.
EMPTY = frozenset(
    "the and for are was were been being this that these those they them their there its with"
    " from into have has had will would can could may might shall should must not but any all each"
    " every some such than then when where which who whom whose what how why does did done you your"
    " our out over also only unless except until excluding provided other however apply applies if"
    " it is be by of to in on at as or an".split()
)
SUPPORT_RULES = """
You check a line of a podcast against its sources. You did not write it. Judge only by the passages
given, never by what you know. Be strict: when in doubt, it is not supported.

For each sentence:
- supported, if factual is true: "yes" only if the passages state everything in the sentence, with
  the same strength and scope. "partly" if some of it is missing or stronger than the source.
  "no" if it is not there.
- states_fact, if factual is false: true if the sentence tells the listener any fact about the
  subject. False for a greeting, a question or a link between two thoughts.
- reason: a few plain words.
- conditions: for each one given, words: the exact words of the line that state it, copied letter
  for letter, or an empty text if the line does not state it. Only if the line is fully true
  without the condition, say why in not_needed_because.

Answer for every sentence and every condition, with its ID.
"""
REPAIR_RULES = """
A line of a podcast failed its checks. Write it again so that it passes. It is spoken by one host.

- Fix every problem listed. Keep what was right, and the same tone.
- Say only what the cited sources state. Use their numbers, names and dates exactly.
- State every condition of a source that you cite, in the source's own words where you can.
- claims holds the IDs of the sources that a sentence rests on. Use only the IDs given.
- A sentence without a source only links two thoughts, and states no fact.
- Leave a sentence out if the sources cannot support it.
"""


@dataclass(frozen=True)
class Condition:
    text: str
    must_keep: bool  # it belongs to a must-keep claim, so it is always said


@dataclass(frozen=True)
class Source:
    """What a sentence may cite: a claim in a script, or a passage in an answer."""

    passage: str
    document: str  # its name
    quote: str = ""
    pdf_table: bool = False
    must_keep: bool = False
    conditions: tuple[Condition, ...] = ()


@dataclass(frozen=True)
class Sentence:
    text: str
    cites: tuple[str, ...] = ()  # none: it only connects, and holds no fact


@dataclass(frozen=True)
class Problem:
    """A warning has the same form, with the code "table", "not_needed" or "negative"."""

    sentence: int  # counted from 0
    code: str
    detail: str


@dataclass(frozen=True)
class Checked:
    problems: tuple[Problem, ...] = ()
    warnings: tuple[Problem, ...] = ()


@dataclass(frozen=True)
class Settled:
    result: Literal["passed", "cut", "needs_you"]
    line: tuple[Sentence, ...]
    checked: Checked
    suggestion: tuple[Sentence, ...] | None = None  # a shorter line that passes, if there is one


type Line = Sequence[Sentence]
type Sources = Mapping[str, Source]


def names_in(texts: Iterable[str]) -> frozenset[str]:
    """Words with a capital in mid-sentence. Give it all the text of the documents, once."""
    return known_names(texts)


# --- in code


def check_in_code(
    line: Line, sources: Sources, known: frozenset[str], pronunciations: Mapping[str, str]
) -> list[Problem]:
    found: list[Problem] = []
    for number, sentence in enumerate(line):
        cited = [sources[name] for name in sentence.cites if name in sources]
        found += [Problem(number, *one) for one in _facts(sentence, cited, known)]
        unknown = [name for name in sentence.cites if name not in sources]
        if unknown or not sentence.text.strip():
            found.append(Problem(number, "no_source", ", ".join(unknown)))
        if address := ADDRESS.search(sentence.text):
            found.append(Problem(number, "address", address[0]))
        if refused := _cannot_say(sentence.text, pronunciations):
            found.append(Problem(number, "cannot_say", refused))
    if not found and (refused := _cannot_say(" ".join(s.text for s in line), pronunciations)):
        # Only the sentences together are unclear.
        found.append(Problem(0, "cannot_say", refused))
    return found


def _facts(
    sentence: Sentence, cited: list[Source], known: frozenset[str]
) -> Iterable[tuple[str, str]]:
    said = wrong_numbers(sentence.text, [source.passage for source in cited])
    allowed: frozenset[str] = frozenset()
    for source in cited:
        allowed |= words_of(source.passage) | words_of(source.document)
    called = [name for name in names(sentence.text, known) if name not in allowed]
    if sentence.cites:
        yield from (("number", shown) for shown in dict.fromkeys(said))
        yield from (("name", name) for name in dict.fromkeys(called))
        yield from (("support", word) for word in _turned_round(sentence.text, cited))
        return
    strong = None if sentence.text.rstrip().endswith("?") else STRONG.search(sentence.text)
    words = [*said, *called, *([str(strong[0])] if strong else [])]
    for word in dict.fromkeys(words):
        yield "no_source", word


def _turned_round(text: str, cited: list[Source]) -> Iterable[str]:
    """ "Must share", where the source says "must not share"."""
    for source in cited:
        # With a condition, both can be right: "may not, unless approved" and "once approved, may".
        if source.conditions:
            continue
        for verb, forbidden in MODAL.findall(source.quote):
            if not forbidden:
                continue
            allowed = any(not no for word, no in MODAL.findall(source.quote) if word == verb)
            said = [no for word, no in MODAL.findall(text) if word.lower() == verb.lower()]
            if said and not any(said) and not allowed and not NEGATIVE.search(text):
                yield f"{verb} {forbidden}"


def _cannot_say(words: str, pronunciations: Mapping[str, str]) -> str:
    try:
        say(tuple(words.split()), dict(pronunciations))
    except CannotSayError as error:
        return str(error)
    return ""


def _warnings(line: Line, sources: Sources) -> Iterable[Problem]:
    whole = " ".join(sentence.text for sentence in line)
    for number, sentence in enumerate(line):
        for name in sentence.cites:
            source = sources[name]
            if source.pdf_table and (said := numbers(sentence.text)):
                yield Problem(number, "table", said[0].shown)
            negative = NEGATIVE.search(source.quote)
            if negative and not NEGATIVE.search(whole):
                yield Problem(number, "negative", negative[0])


# --- by the model


class ConditionJudged(BaseModel):
    id: str
    words: str | None = None
    not_needed_because: str | None = None


class SentenceJudged(BaseModel):
    id: str
    supported: Literal["yes", "partly", "no"] | None = None
    states_fact: bool | None = None
    reason: str | None = None
    conditions: list[ConditionJudged] = []


class Judged(BaseModel):
    sentences: list[SentenceJudged]


def _judge(line: Line, sources: Sources, seconds: float) -> Checked:
    conditions: dict[str, tuple[int, Source, Condition]] = {}
    asked: list[dict[str, Any]] = []
    for number, sentence in enumerate(line):
        mine = {
            f"{name}.{n}": (number, sources[name], one)
            for name in sentence.cites
            for n, one in enumerate(sources[name].conditions, 1)
        }
        asked.append(
            {
                "id": f"s{number}",
                "text": sentence.text,
                "factual": bool(sentence.cites),
                "passages": list(dict.fromkeys(sources[n].passage for n in sentence.cites)),
                "conditions": [{"id": key, "text": one.text} for key, (_, _, one) in mine.items()],
            }
        )
        # A condition of a source that two sentences cite has to be said only once.
        conditions = mine | conditions
    whole = " ".join(sentence.text for sentence in line)
    data = {"line": whole, "sentences": asked}
    told = {one.id: one for one in ask("support", SUPPORT_RULES, data, Judged, seconds).sentences}

    def near(name: str) -> str:
        """The sentences about a source, and those right after them that are about nothing else."""
        return " ".join(
            one.text
            for number, one in enumerate(line)
            if name in one.cites or (number and name in line[number - 1].cites and not one.cites)
        )

    problems: list[Problem] = []
    for number, sentence in enumerate(line):
        one = told.get(f"s{number}") or SentenceJudged(id="")
        reason = (one.reason or "")[:300]
        if sentence.cites and one.supported != "yes":
            problems.append(Problem(number, "support", reason))
        if not sentence.cites and one.states_fact is not False:
            problems.append(Problem(number, "states_fact", reason))
    warnings: list[Problem] = []
    for key, (number, source, condition) in conditions.items():
        replies = [c for one in told.values() for c in one.conditions if c.id == key]
        excuse = next((c.not_needed_because for c in replies if c.not_needed_because), "")
        said = near(key.rpartition(".")[0])
        if any(_states(c.words or "", condition, source, said) for c in replies):
            continue
        if excuse and not condition.must_keep:
            warnings.append(Problem(number, "not_needed", f"{condition.text}: {excuse}"[:300]))
        else:
            problems.append(Problem(number, "condition", condition.text))
    return Checked(tuple(problems), tuple(warnings))


def _states(words: str, condition: Condition, source: Source, line: str) -> bool:
    """The judge may be wrong. Its words must be in the line and be about this condition.

    A word that the rest of the claim also has proves nothing: "all changes need approval" shares
    "changes" with "unless the change is pre-approved", and hides it.
    """
    if not words.strip() or locate(words, line) is None:
        return False
    if locate(condition.text, line) is not None:
        return True
    place = locate(condition.text, source.quote)
    rest = source.quote[: place[0]] + source.quote[place[1] :] if place else source.quote
    return bool((content(condition.text) - content(rest)) & content(words))


def content(text: str) -> set[str]:
    """Numbers, and words that mean something, without their endings."""
    words = {
        re.sub(r"(ing|ed|es|al|s|e)$", "", word) if len(word) > 4 else word
        for word in re.findall(r"[^\W\d_]{3,}", text.lower())
        if word not in EMPTY
    }
    return words | {fact.value for fact in numbers(text)}


# --- all of it


def check_line(
    line: Line,
    sources: Sources,
    known: frozenset[str],
    pronunciations: Mapping[str, str],
    seconds: float = 600,
) -> Checked:
    """Every check. The model is asked only about a line that passes the checks in code."""
    if problems := check_in_code(line, sources, known, pronunciations):
        return Checked(tuple(problems))
    judged = _judge(line, sources, seconds)
    return Checked(judged.problems, (*_warnings(line, sources), *judged.warnings))


class SentenceReply(BaseModel):
    text: str
    claims: list[str] = []


class LineReply(BaseModel):
    sentences: list[SentenceReply]


def repair(
    line: Line, problems: Sequence[Problem], sources: Sources, seconds: float = 600
) -> tuple[Sentence, ...]:
    """Asks the model once for a better line. The result is not checked yet."""
    cited = {name for sentence in line for name in sentence.cites}
    data = {
        "sentences": [{"text": one.text, "claims": list(one.cites)} for one in line],
        "problems": [
            {"sentence": one.text, "problem": MEANING.get(p.code, p.code), "detail": p.detail}
            for p in problems
            for one in [line[p.sentence]]
        ],
        "sources": [
            {
                "id": name,
                "passage": source.passage,
                "quote": source.quote,
                "conditions": [one.text for one in source.conditions],
            }
            for name, source in sources.items()
            if name in cited
        ],
    }
    reply = ask("repair", REPAIR_RULES, data, LineReply, seconds)
    return tuple(
        Sentence(" ".join(one.text.split()), tuple(dict.fromkeys(one.claims)))
        for one in reply.sentences
        if one.text.strip()
    )


def settle(
    line: Line,
    sources: Sources,
    known: frozenset[str],
    pronunciations: Mapping[str, str],
    stated_elsewhere: frozenset[str] = frozenset(),
) -> Settled:
    """Checks, repairs once, checks again, and then keeps the line, cuts it or asks a person.

    `stated_elsewhere` holds the must-keep claims that another line states. A model that does not
    answer raises its error, and nothing is cut.
    """
    line = tuple(line)
    checked = check_line(line, sources, known, pronunciations)
    if not checked.problems:
        return Settled("passed", line, checked)
    better = repair(line, checked.problems, sources)
    if better:
        again = check_line(better, sources, known, pronunciations)
        if not again.problems:
            return Settled("passed", better, again)
        line, before, checked = better, line, again
    else:
        before = line
    held = {
        name
        for sentence in (*before, *line)
        for name in sentence.cites
        if name in sources and sources[name].must_keep
    }
    silent = any(p.code == "cannot_say" and line[p.sentence].cites for p in checked.problems)
    if not (held - stated_elsewhere or silent):
        return Settled("cut", line, checked)
    failed = {problem.sentence for problem in checked.problems}
    rest = tuple(one for number, one in enumerate(line) if number not in failed)
    passes = rest and not check_line(rest, sources, known, pronunciations).problems
    return Settled("needs_you", line, checked, rest if passes else None)


# --- the fake model


def _fake_support(data: dict[str, Any]) -> dict[str, Any]:
    """Agrees with everything, and finds a condition only where the line has its words."""
    line = data["line"]
    return {
        "sentences": [
            {
                "id": one["id"],
                "supported": "yes" if one["factual"] else None,
                "states_fact": False,
                "conditions": [
                    {"id": c["id"], "words": c["text"] if locate(c["text"], line) else ""}
                    for c in one["conditions"]
                ],
            }
            for one in data["sentences"]
        ]
    }


def _fake_repair(data: dict[str, Any]) -> dict[str, Any]:
    """Reads the whole sentences that hold the sources' quotes."""
    said: dict[str, list[str]] = {}
    for source in data["sources"]:
        place = locate(source["quote"], source["passage"]) if source["quote"] else None
        for part in re.split(rf"{SENTENCE_END.pattern}|\n", source["passage"]):
            wanted = [source["quote"], *source["conditions"]]
            if place is None or any(locate(words, part) or part in words for words in wanted):
                said.setdefault(" ".join(part.split()), []).append(source["id"])
    return {"sentences": [{"text": text, "claims": ids} for text, ids in said.items()]}


REPLIES["support"] = _fake_support
REPLIES["repair"] = _fake_repair
