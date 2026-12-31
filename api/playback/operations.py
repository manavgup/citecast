"""Adding and removing questions (ES-02 sections 5 and 7).

These functions take a playlist and return a new one. They do not read or write anything, so the
same rules can be tested with thousands of random changes.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from uuid import UUID, uuid4

from api.playback.model import Item, Playlist, Question, Segment
from api.playback.order_keys import first_keys, keys_between
from api.playback.positions import find

NewId = Callable[[], UUID]
# Past this length, the keys of the whole playlist are written again (ES-02 section 9).
LONGEST_KEY = 48


class AnchorNotFoundError(Exception):
    """The place where the question was asked is no longer in the playlist."""


class ParentNotFoundError(Exception):
    """The question that this one follows is no longer in the playlist."""


class HasFollowupsError(Exception):
    def __init__(self, count: int) -> None:
        super().__init__(f"Follow-ups that would go too: {count}")
        self.count = count


@dataclass(frozen=True)
class Answer:
    """What the hosts say, in order: the question aloud, the answer, and the way back."""

    acknowledgement: tuple[Segment, ...]
    answer: tuple[Segment, ...]
    bridge: Segment | None

    @property
    def segments(self) -> tuple[Segment, ...]:
        return (*self.acknowledgement, *self.answer, *((self.bridge,) if self.bridge else ()))


def question_at(playlist: Playlist, question: Question) -> UUID | None:
    """The question whose answer is playing at this one's anchor, if any.

    A question asked during an answer is a follow-up to it (ES-01 section 4).
    """
    place = find(playlist, question.anchor)
    if place is None:
        raise AnchorNotFoundError
    return playlist.items[place.item].question_id


def thread_order(questions: Sequence[Question], root: UUID) -> list[UUID]:
    """A question, then its follow-ups in the order they were asked, each with its own."""
    children = sorted(
        (q for q in questions if q.parent_id == root), key=lambda q: (q.created_at, q.id)
    )
    return [root, *(name for child in children for name in thread_order(questions, child.id))]


def _root(playlist: Playlist, question_id: UUID) -> Question:
    question = playlist.question(question_id)
    while question and question.parent_id:
        question = playlist.question(question.parent_id)
    if question is None:
        raise ParentNotFoundError
    return question


def _check(playlist: Playlist, question: Question, answer: Answer) -> None:
    if playlist.question(question.id):
        raise ValueError("This question is already in the playlist.")
    if not 1 <= len(answer.acknowledgement) <= 2 or not answer.answer:
        raise ValueError("An answer needs one or two opening lines and something to say.")
    if (answer.bridge is None) != (question.parent_id is not None):
        raise ValueError("A question has one bridge. A follow-up has none of its own.")
    parts = [("acknowledgement", s) for s in answer.acknowledgement]
    parts += [("answer", s) for s in answer.answer]
    parts += [("bridge", answer.bridge)] if answer.bridge else []
    if any(segment.origin != origin or not segment.sentences for origin, segment in parts):
        raise ValueError("A line is empty, or is not the kind it was given as.")
    ids = [segment.id for segment in answer.segments]
    if len(set(ids)) != len(ids) or {i.segment.id for i in playlist.items} & set(ids):
        raise ValueError("A segment version may be used only once in a playlist.")


def _followup_place(playlist: Playlist, question: Question) -> int:
    if question.parent_id is None or playlist.question(question.parent_id) is None:
        raise ParentNotFoundError
    root = _root(playlist, question.parent_id)
    order = thread_order([*playlist.questions, question], root.id)
    before = order[order.index(question.id) - 1]
    return 1 + max(
        number
        for number, item in enumerate(playlist.items)
        if item.question_id == before and item.segment.origin != "bridge"
    )


def _split(items: list[Item], number: int, sentence: int, new_id: NewId) -> None:
    item = items[number]
    keys = keys_between(item.order_key, _key(items, number + 1), 1)
    items[number : number + 1] = [
        replace(item, id=new_id(), end=sentence),
        replace(item, id=new_id(), first=sentence, order_key=keys[0]),
    ]


def _key(items: list[Item], number: int) -> str | None:
    return items[number].order_key if 0 <= number < len(items) else None


def _question_place(
    playlist: Playlist, question: Question, items: list[Item], new_id: NewId
) -> tuple[int, int]:
    """Where a new thread starts, and its chapter. Splits an item if the place is inside it."""
    place = find(playlist, question.anchor)
    if place is None:
        raise AnchorNotFoundError
    item = items[place.item]
    if item.question_id is not None:
        raise ValueError("A question asked during an answer must be a follow-up.")
    sentence = place.sentence if question.spoken else place.sentence + 1
    number = place.item
    if item.first < sentence < item.end:
        _split(items, number, sentence, new_id)
    if sentence > item.first:
        number += 1

    # Threads that are already between the same two sentences: earlier chapter first, then the
    # question that was asked first.
    start = number
    while start and items[start - 1].question_id is not None:
        start -= 1
    mine = (item.chapter, question.created_at, question.id)
    number = start
    while number < len(items) and (there := items[number].question_id) is not None:
        root = _root(playlist, there)
        if (items[number].chapter, root.created_at, root.id) > mine:
            break
        number += 1
    return number, item.chapter


def insert(
    playlist: Playlist, question: Question, answer: Answer, new_id: NewId = uuid4
) -> Playlist:
    """Adds an answer where its question was asked, wherever the listener is now."""
    _check(playlist, question, answer)
    items = list(playlist.items)
    if question.parent_id is None:
        number, chapter = _question_place(playlist, question, items, new_id)
    else:
        number = _followup_place(playlist, question)
        chapter = items[number - 1].chapter
    keys = keys_between(_key(items, number - 1), _key(items, number), len(answer.segments))
    items[number:number] = [
        Item(new_id(), key, chapter, segment, 0, len(segment.sentences), question.id)
        for key, segment in zip(keys, answer.segments, strict=True)
    ]
    return Playlist(_shorten(items), (*playlist.questions, question))


def remove(
    playlist: Playlist,
    question_id: UUID,
    *,
    include_followups: bool = False,
    new_id: NewId = uuid4,
) -> Playlist:
    """Takes out a question with its follow-ups, and joins the sentences it had parted."""
    if playlist.question(question_id) is None:
        raise ValueError("This question is not in the playlist.")
    gone = set(thread_order(playlist.questions, question_id))
    if len(gone) > 1 and not include_followups:
        raise HasFollowupsError(len(gone) - 1)
    items: list[Item] = []
    for item in playlist.items:
        if item.question_id in gone:
            continue
        last = items[-1] if items else None
        if last and last.segment.id == item.segment.id and last.end == item.first:
            items[-1] = replace(last, id=new_id(), end=item.end)
        else:
            items.append(item)
    return Playlist(tuple(items), tuple(q for q in playlist.questions if q.id not in gone))


def _shorten(items: list[Item]) -> tuple[Item, ...]:
    if all(len(item.order_key) <= LONGEST_KEY for item in items):
        return tuple(items)
    keys = first_keys(len(items))
    return tuple(replace(i, order_key=key) for i, key in zip(items, keys, strict=True))


def change_voices(voices: dict[str, str], wanted: dict[str, str]) -> dict[str, str]:
    """The new voice for each speaker. Items do not change (ES-02 section 7.5)."""
    if wanted.keys() != voices.keys():
        raise ValueError("Give a voice to every speaker, and to nobody else.")
    if not 1 <= len(wanted) <= 4 or len(set(wanted.values())) != len(wanted):
        raise ValueError("One to four speakers, each with their own voice.")
    return dict(wanted)
