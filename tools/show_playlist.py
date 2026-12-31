"""Runs the playlist engine on the sample episode in the database, and prints what would play.

    docker compose exec -T api python - < tools/show_playlist.py

The sentences come from the database. The answers here are example text, and nothing is saved.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import text

from api.database import engine
from api.playback.model import Origin, Playlist, Position, Question, Segment, Sentence
from api.playback.operations import Answer, HasFollowupsError, insert, remove
from api.playback.playlist import read_items
from api.playback.positions import word_at

START = datetime(2026, 1, 1, tzinfo=UTC)


def say(origin: Origin, speaker: str, *lines: str) -> Segment:
    sentences = (Sentence(f"s{n}", tuple(line.split())) for n, line in enumerate(lines, 1))
    return Segment(uuid4(), speaker, origin, tuple(sentences))


def show(title: str, playlist: Playlist, chapter: int) -> None:
    print(f"\n== {title}")
    for item in playlist.items:
        if item.chapter == chapter:
            mark = "  " if item.question_id is None else "> "
            for number, sentence in enumerate(item.sentences, item.first + 1):
                part = f"{item.segment.origin} {item.segment.speaker_id} s{number}"
                print(f"{mark}{part:26} {' '.join(sentence.words)}")


def main() -> None:
    with engine().connect() as connection:
        query = """
            select b.id from branch b join episode_version v on v.id = b.episode_version_id
            where b.listener_id is null and v.title like 'Your first change%'
            order by v.number desc limit 1
        """
        master: UUID = connection.execute(text(query)).scalar_one()
        original = Playlist(read_items(connection, master))

    line = next(i for i in original.items if i.chapter == 2 and len(i.sentences) == 3)
    saved = Position(line.segment.id, "s3", 5)
    show("1. Chapter 2 as published", original, 2)
    print(f"\nSaved place: {line.segment.speaker_id}, s3, word 6 = {word_at(original, saved)!r}")

    first = Question(uuid4(), START, Position(line.segment.id, "s2", 4))
    playlist = insert(
        original,
        first,
        Answer(
            (
                say("acknowledgement", "host_b", "We have a question."),
                say("acknowledgement", "host_b", "Who decides what goes on that list?"),
            ),
            (say("answer", "host_a", "Example answer: the policy does not say who decides."),),
            say("bridge", "host_a", "Back to standard changes."),
        ),
    )
    show("2. A question typed during sentence 2 of that line", playlist, 2)
    print(f"\nSaved place is still the same word: {word_at(playlist, saved)!r}")

    during = next(i for i in playlist.items if i.segment.origin == "answer")
    followup = Question(
        uuid4(),
        START + timedelta(minutes=1),
        Position(during.segment.id, "s1", 0),
        parent_id=first.id,
    )
    playlist = insert(
        playlist,
        followup,
        Answer(
            (say("acknowledgement", "host_b", "So who should I ask?"),),
            (say("answer", "host_a", "Example answer: the policy does not cover that."),),
            None,
        ),
    )
    show("3. A follow-up asked during the answer goes before the bridge", playlist, 2)

    try:
        remove(playlist, first.id)
    except HasFollowupsError as refused:
        print(f"\nRemoving the question is refused at first: {refused}")
    after = remove(playlist, first.id, include_followups=True)
    show("4. Removed, with its follow-up", after, 2)
    same = list(after.words()) == list(original.words())
    print(f"\nSame words and positions as published: {same}")
    if not same or word_at(after, saved) != word_at(original, saved):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
