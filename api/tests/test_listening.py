"""M3.6 to M3.9, M3.11, M3.12 and M3.14, through the API and the real job queue."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text

from api.episodes import sample
from api.main import app
from api.playback import answers
from api.playback.branches import open_branch
from api.playback.questions import MOVES, State, move
from api.tests.api_client import client
from api.tests.listening import Player, drain

STANDARD = "What counts as a standard change?"
ANSWER = [
    "acknowledgement: We have a question.",
    "acknowledgement: What counts as a standard change?",
    "answer: One that is on the pre-approved list.",
    "answer: It must be low risk, done before, and already tested.",
    "bridge: Got it. Back to the episode.",
]


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return connection.execute(text(f"select count(*) from {table}")).scalar_one()


@pytest.mark.proves("M3.6")
def test_a_copy_plays_the_whole_script_with_audio_and_times(player: Player) -> None:
    assert player.playlist["version"] == 1
    assert [c["title"] for c in player.playlist["chapters"]] == [
        "Write the spec",
        "Choose the right path",
        "Review and release",
    ]
    for item in player.items:
        lines = player.playlist["segments"][item["segment_version_id"]]
        assert [t["id"] for t in item["render"]["sentences"]] == [line["id"] for line in lines]
        assert [len(t["words"]) for t in item["render"]["sentences"]] == [
            len(line["words"]) for line in lines
        ]
        assert player.http.get(item["render"]["url"]).status_code == 200
    for chapter in player.playlist["chapters"]:
        lines = [i["segment_version_id"] for i in player.items if i["chapter"] == chapter["number"]]
        starts = chapter["audio"]["starts"]
        assert sorted(starts, key=starts.__getitem__) == lines
        assert player.http.get(chapter["audio"]["url"]).headers["content-type"] == "audio/mp4"
    cited = {
        c for lines in player.playlist["segments"].values() for s in lines for c in s["citations"]
    }
    assert cited and cited <= player.playlist["passages"].keys()


@pytest.mark.proves("T-BRN-12", "M3.6")
def test_a_hundred_copies_store_no_new_audio(player: Player, studio: Engine) -> None:
    tables = ("segment_version", "audio_render", "chapter_audio")
    before = [count(studio, table) for table in tables]
    copy = """
        insert into listener (id, name, password_hash)
        select gen_random_uuid(), 'n' || n, 'x' from generate_series(1, 99) n returning id
    """
    with studio.begin() as connection:
        for listener in connection.execute(text(copy)).scalars().all():
            open_branch(connection, player.version, listener)
    assert count(studio, "branch") == 101
    assert [count(studio, table) for table in tables] == before


@pytest.mark.proves("M3.6")
def test_two_devices_opening_at_once_get_the_same_copy(player: Player) -> None:
    ben = [client("ben") for _ in range(4)]
    address = f"/episode-versions/{player.version}/branch"
    with ThreadPoolExecutor(4) as pool:
        waiting = [pool.submit(caller.post, address) for caller in ben]
        copies = {one.result().json()["branch_id"] for one in waiting}
    assert len(copies) == 1 and copies != {player.branch}
    assert player.open().branch not in copies


@pytest.mark.proves("T-BRN-11", "M3.6")
def test_to_anyone_else_a_copy_does_not_exist(player: Player) -> None:
    question = player.ask_and_wait(STANDARD, player.place(1))["question_id"]
    ben, branch = client("ben"), f"/branches/{player.branch}"
    voices = {"host_a": "calm", "host_b": "clear"}
    asked = {
        "request_id": str(uuid4()),
        "branch_version": 2,
        "input": "text",
        "text": "Hello?",
        "anchor": player.place(0),
    }
    place = {"position": player.place(0), "percent": 1, "device_id": str(uuid4())}
    calls: list[tuple[str, str, Any]] = [
        ("GET", f"{branch}/playlist", None),
        ("POST", f"{branch}/questions", asked),
        ("PUT", f"{branch}/voices", {"branch_version": 2, "voices": voices}),
        ("PUT", f"{branch}/progress", place),
        ("GET", f"{branch}/progress?device_id={uuid4()}", None),
        ("GET", f"{branch}/events", None),
        ("GET", f"/questions/{question}", None),
        ("POST", f"/questions/{question}/cancel", None),
        ("POST", f"/questions/{question}/retry", None),
        ("DELETE", f"/questions/{question}?branch_version=2", None),
    ]
    known = {(m, r) for r, ways in app.openapi()["paths"].items() for m in ways}
    private = {(m.upper(), r) for m, r in known if "{branch}" in r or "{question}" in r}
    assert len(private) == len(calls), "A new private call needs a line in this test"
    for method, address, body in calls:
        answer = ben.request(method, address, json=body)
        assert (answer.status_code, answer.json()["detail"]) == (404, {"code": "not_found"})
        assert client().request(method, address, json=body).status_code == 401
    assert player.load().playlist["version"] == 2


@pytest.mark.proves("M3.7", "M3.8")
def test_an_answer_plays_after_the_sentence_and_the_script_goes_on(player: Player) -> None:
    before = player.spoken()
    asked = player.ask_and_wait("what counts as a STANDARD change", player.place(1, 0, 3))
    assert asked["state"] == "inserted"
    assert player.playlist["version"] == 2
    assert player.spoken() == [*before[:3], *ANSWER, *before[3:]]
    assert {i["reviewed"] for i in player.items if i["question_id"]} == {False}
    assert all(player.http.get(item["render"]["url"]).status_code == 200 for item in player.items)


@pytest.mark.proves("T-BRN-04", "M3.7")
def test_the_same_request_ten_times_is_one_question(player: Player, studio: Engine) -> None:
    anchor, request = player.place(1), str(uuid4())
    callers = [client("ana") for _ in range(5)]

    def send(number: int) -> Any:
        mine = Player(callers[number % 5], studio, player.version, player.branch, player.playlist)
        return mine.ask(STANDARD, anchor, request_id=request)

    with ThreadPoolExecutor(5) as pool:
        first = list(pool.map(send, range(5)))
    drain(studio, "live")
    # Sent again after the answer is in, when the branch version has moved on.
    again = [send(number) for number in range(5)]
    assert {r.status_code for r in first + again} == {202}
    assert len({r.json()["question_id"] for r in first + again}) == 1
    assert player.load().spoken().count(ANSWER[0]) == 1
    changed = player.ask("Something else?", anchor, request_id=request)
    assert (changed.status_code, changed.json()["detail"]["code"]) == (422, "request_id_reused")


@pytest.mark.proves("T-BRN-05", "M3.7", "M3.8")
def test_an_old_version_is_refused_and_can_be_sent_again(player: Player, studio: Engine) -> None:
    other = Player(client("ana"), studio, player.version).open()
    voices = {"host_a": "calm", "host_b": "clear"}
    body = {"branch_version": 1, "voices": voices}
    changed = other.http.put(f"/branches/{other.branch}/voices", json=body)
    assert changed.json() == {"version": 2}
    request = str(uuid4())
    refused = player.ask(STANDARD, player.place(1), request_id=request)
    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "stale_branch", "version": 2}
    assert player.load().playlist["voices"] == voices
    assert {item["render"]["voice"] for item in player.items} == {"warm", "bright"}
    assert player.ask_and_wait(STANDARD, player.place(1), request_id=request)["state"] == "inserted"
    drain(studio, "background")
    heard = {(i["speaker_id"], i["render"]["voice"]) for i in player.load().items}
    assert heard == set(voices.items())


@pytest.mark.proves("M3.8")
@pytest.mark.parametrize(
    "voices",
    [{"host_a": "warm"}, {"host_a": "warm", "host_b": "warm"}, {"host_a": "x", "host_b": "warm"}],
)
def test_bad_voices_are_refused(player: Player, voices: dict[str, str]) -> None:
    body = {"branch_version": 1, "voices": voices}
    assert player.http.put(f"/branches/{player.branch}/voices", json=body).status_code == 422
    assert player.load().playlist["version"] == 1


@pytest.mark.proves("M3.8")
def test_removing_through_the_api_puts_the_script_back(player: Player) -> None:
    original = player.content()
    first = player.ask_and_wait(STANDARD, player.place(1))["question_id"]
    during = next(n for n, i in enumerate(player.items) if i["origin"] == "answer")
    second = player.ask_and_wait(STANDARD, player.place(during))
    assert second["parent_question_id"] == first
    assert [line for line in player.spoken() if line.startswith("bridge")] == ANSWER[4:]
    refused = player.remove(first)
    assert refused.json()["detail"] == {"code": "has_followups", "count": 1}
    assert player.remove(first, include_followups=True).json() == {"version": 4}
    assert player.load().content() == original
    assert {q["state"] for q in player.playlist["questions"]} == {"removed"}
    again = player.remove(first)
    assert again.json()["detail"] == {"code": "not_allowed", "state": "removed"}


@pytest.mark.proves("T-BRN-09", "M3.11")
def test_a_late_answer_lands_where_it_was_asked(
    player: Player, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(answers, "SLOW_SECONDS", 1e-6)
    before = player.spoken()
    asked = player.ask("Who has to review my change?", player.place(1)).json()["question_id"]
    # Meanwhile the listener seeks to chapter 3 and that place is saved.
    third = next(n for n, i in enumerate(player.items) if i["chapter"] == 3)
    place, device = player.place(third), str(uuid4())
    body = {"position": place, "percent": 70, "device_id": device}
    assert player.http.put(f"/branches/{player.branch}/progress", json=body).status_code == 204
    assert player.question(asked)["state"] == "captured"
    drain(player.engine, "live")
    after = player.load().spoken()
    assert after[:3] == before[:3] and after[3] == ANSWER[0] and after[-1] == before[-1]
    saved = player.http.get(f"/branches/{player.branch}/progress?device_id={device}").json()
    assert saved["position"] == place


@pytest.mark.proves("M3.12")
def test_each_device_keeps_its_own_place(player: Player, studio: Engine) -> None:
    address = f"/branches/{player.branch}/progress"
    phone, desk, new = (str(uuid4()) for _ in range(3))

    def where(device: str) -> Any:
        return player.http.get(address, params={"device_id": device}).json()

    assert where(new) == {"position": None, "other_device": None}
    for device, item in ((phone, 2), (desk, 5)):
        body = {"position": player.place(item), "percent": 10, "device_id": device}
        assert player.http.put(address, json=body).status_code == 204
    assert where(phone) == {"position": player.place(2), "other_device": player.place(5)}
    assert where(desk) == {"position": player.place(5), "other_device": None}
    assert where(new) == {"position": player.place(5), "other_device": None}
    with studio.begin() as owner:
        owner.execute(text("update listening_progress set saved_at = now() - interval '2 hours'"))
    assert where(phone)["other_device"] is None
    wrong = player.place(2) | {"word": 999}
    body = {"position": wrong, "percent": 10, "device_id": phone}
    assert player.http.put(address, json=body).json()["detail"]["code"] == "anchor_not_found"
    assert player.load().playlist["version"] == 1


@pytest.mark.proves("M3.12")
@pytest.mark.parametrize("last", [False, True])
def test_a_place_in_a_removed_answer_moves_to_the_script(player: Player, last: bool) -> None:
    at = len(player.items) - 1 if last else 1
    size = player.items[at]["sentences"][1]
    question = player.ask_and_wait(STANDARD, player.place(at, size - 1))["question_id"]
    inside = next(n for n, i in enumerate(player.items) if i["origin"] == "answer")
    device = str(uuid4())
    body = {"position": player.place(inside, 1, 2), "percent": 10, "device_id": device}
    address = f"/branches/{player.branch}/progress"
    assert player.http.put(address, json=body).status_code == 204
    assert player.remove(question).status_code == 200
    player.load()
    expected = player.place(at, size - 1) if last else player.place(2)
    saved = player.http.get(address, params={"device_id": device}).json()
    assert saved["position"] == expected


@pytest.mark.proves("M3.14")
@pytest.mark.parametrize(
    ("words", "state", "result"),
    [
        (STANDARD, "inserted", {}),
        (
            "Who keeps the pre-approved list?",
            "not_covered",
            {
                "reason": "not_in_documents",
                "text": "The policy does not say.",
            },
        ),
        ("Who has to review my change?", "inserted", {}),
        (
            "How long do I watch a release?",
            "text_only",
            {"text": "Watch it for 30 minutes after release."},
        ),
        ("What happens when everything breaks?", "failed", {}),
        ("What is the weather?", "not_covered", {"reason": "no_prepared_answer"}),
    ],
)
def test_every_kind_of_prepared_answer(
    player: Player,
    monkeypatch: pytest.MonkeyPatch,
    words: str,
    state: str,
    result: dict[str, str],
) -> None:
    monkeypatch.setattr(answers, "SLOW_SECONDS", 1e-6)
    before = player.content()
    asked = player.ask_and_wait(words, player.place(1))
    assert (asked["state"], asked["result"], asked["text"]) == (state, result, words)
    # The host says the question aloud, whether or not there is an answer (D22).
    says = [line["text"] for line in asked["say"]] if asked["say"] else player.spoken()
    if state in ("inserted", "not_covered") and result.get("reason") != "no_prepared_answer":
        assert any(words in line for line in says)
        assert all(line["render"] for line in asked["say"])
    if state != "inserted":
        assert (player.content(), player.playlist["version"]) == (before, 1)


@pytest.mark.proves("M3.14")
def test_each_prepared_answer_has_the_question_as_a_host_says_it() -> None:
    for file in sample.FILES:
        for one in sample.read(file).answers:
            opening = [
                line.sentences[0][0] for line in one.lines if line.origin == "acknowledgement"
            ]
            assert opening == ["We have a question.", one.asks[0]]


@pytest.mark.proves("M3.14")
def test_a_slow_answer_does_not_keep_the_worker_from_others(player: Player, studio: Engine) -> None:
    slow = player.ask("Who has to review my change?", player.place(1)).json()["question_id"]
    ben = Player(client("ben"), studio, player.version).open()
    assert ben.ask_and_wait(STANDARD, ben.place(1))["state"] == "inserted"
    assert player.question(slow)["state"] == "preparing"


@pytest.mark.proves("M3.7")
def test_only_a_few_questions_wait_at_once(player: Player, studio: Engine) -> None:
    sent = [player.ask(STANDARD, player.place(1)).status_code for _ in range(4)]
    assert sent == [202, 202, 202, 429]
    drain(studio, "live")
    player.load()
    assert player.ask(STANDARD, player.place(0)).status_code == 202


@pytest.mark.proves("M3.12")
def test_only_the_latest_devices_are_kept(player: Player, studio: Engine) -> None:
    for number in range(23):
        body = {"position": player.place(0), "percent": number, "device_id": str(uuid4())}
        address = f"/branches/{player.branch}/progress"
        assert player.http.put(address, json=body).status_code == 204
    assert count(studio, "listening_progress") == 20


@pytest.mark.proves("M3.8")
def test_an_answer_made_during_a_voice_change_follows_it(player: Player, studio: Engine) -> None:
    question = UUID(player.ask(STANDARD, player.place(1)).json()["question_id"])
    commit = answers.answer({"question_id": str(question)})
    body = {"branch_version": 1, "voices": {"host_a": "calm", "host_b": "clear"}}
    assert player.http.put(f"/branches/{player.branch}/voices", json=body).status_code == 200
    drain(studio, "background")
    with studio.begin() as connection:
        commit(connection)
    drain(studio, "background")
    assert {i["render"]["voice"] for i in player.load().items} == {"calm", "clear"}


@pytest.mark.proves("M3.9")
def test_every_move_between_states(player: Player, studio: Engine) -> None:
    question = player.ask(STANDARD, player.place(1)).json()["question_id"]
    states: list[State] = list(MOVES)
    with studio.connect() as connection:
        for start in states:
            for to in states:
                set_state = text("update question set state = :s where id = :q")
                connection.execute(set_state, {"s": start, "q": question})
                assert move(connection, question, to) is (to in MOVES[start]), (start, to)


@pytest.mark.proves("M3.9")
def test_cancel_before_and_after_the_answer(player: Player, studio: Engine) -> None:
    early = player.ask(STANDARD, player.place(1)).json()["question_id"]
    assert player.http.post(f"/questions/{early}/cancel").json() == {"state": "cancelled"}
    drain(studio, "live")
    assert player.question(early)["state"] == "cancelled"
    assert player.load().playlist["version"] == 1
    late = player.ask_and_wait(STANDARD, player.place(1))["question_id"]
    assert player.http.post(f"/questions/{late}/cancel").json() == {"state": "inserted"}


@pytest.mark.proves("M3.9")
def test_retry_only_after_a_failure(player: Player, studio: Engine) -> None:
    broken = player.ask_and_wait("What happens when everything breaks?", player.place(1))
    address = f"/questions/{broken['question_id']}/retry"
    assert player.http.post(address).json() == {"state": "preparing"}
    assert player.http.post(address).json()["detail"]["code"] == "not_allowed"
    drain(studio, "live")
    assert player.question(broken["question_id"])["state"] == "failed"


@pytest.mark.proves("M3.9")
def test_a_question_that_nothing_finishes_fails_after_two_minutes(
    player: Player, studio: Engine
) -> None:
    asked = player.ask(STANDARD, player.place(1)).json()["question_id"]
    for minutes, state in ((1, "captured"), (3, "failed")):
        with studio.begin() as owner:
            change = "update question set changed_at = now() - make_interval(mins => :m)"
            owner.execute(text(change), {"m": minutes})
        # Opening the episode again is enough. Nobody has to ask for this question.
        (seen,) = player.load().playlist["questions"]
        assert (seen["question_id"], seen["state"]) == (asked, state)
    # The worker comes back too late. It must not add an answer to a question that failed.
    drain(studio, "live")
    assert player.load().playlist["version"] == 1


@pytest.mark.proves("M3.7")
@pytest.mark.parametrize(
    "change",
    [{"text": " "}, {"text": "x" * 1001}, {"text": "a\0b"}, {"input": "video"}, {"extra": 1}],
)
def test_a_bad_question_is_refused(player: Player, change: dict[str, Any]) -> None:
    assert player.ask("Hello?", player.place(1), **change).status_code == 422
    assert player.load().playlist["questions"] == []


@pytest.mark.proves("M3.7")
def test_a_place_outside_this_copy_is_refused(player: Player) -> None:
    for anchor in (
        player.place(1) | {"segment_version_id": str(uuid4())},
        player.place(1) | {"sentence_id": "s99"},
        player.place(1) | {"word": 99},
    ):
        refused = player.ask(STANDARD, anchor)
        assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "anchor_not_found")


@pytest.mark.proves("T-SPK-03", "M5.7")
def test_changing_one_speaker_renders_only_that_speaker(player: Player, studio: Engine) -> None:
    before = {
        item["segment_version_id"]: (
            item["speaker_id"],
            item["render"]["id"],
            item["render"]["voice"],
        )
        for item in player.items
        if item["origin"] == "script"
    }
    body = {"branch_version": 1, "voices": {"host_a": "calm", "host_b": "bright"}}
    assert player.http.put(f"/branches/{player.branch}/voices", json=body).status_code == 200
    drain(studio, "background")
    player.load()
    changed = 0
    kept = 0
    for item in player.items:
        if item["origin"] != "script":
            continue
        speaker, render_id, voice = before[item["segment_version_id"]]
        if speaker == "host_a":
            assert item["render"]["voice"] == "calm"
            assert item["render"]["id"] != render_id
            changed += 1
        else:
            assert (item["render"]["id"], item["render"]["voice"]) == (render_id, voice)
            kept += 1
    assert changed and kept
    # The other speaker's stored files are the ones already made for the published episode.
    assert {voice for speaker, _, voice in before.values() if speaker == "host_b"} == {"bright"}


@pytest.mark.proves("M5.7", "M5.5")
def test_a_voice_change_makes_a_chapter_file_in_the_new_voices(
    player: Player, studio: Engine
) -> None:
    body = {"branch_version": 1, "voices": {"host_a": "calm", "host_b": "bright"}}
    assert player.http.put(f"/branches/{player.branch}/voices", json=body).status_code == 200
    # Until the new files are ready, the copy has no chapter file in the old voices.
    player.load()
    assert all(chapter["audio"] is None for chapter in player.playlist["chapters"])
    drain(studio, "background")
    player.load()
    assert player.playlist["voices"] == {"host_a": "calm", "host_b": "bright"}
    for chapter in player.playlist["chapters"]:
        assert chapter["audio"]
        assert player.http.get(chapter["audio"]["url"]).status_code == 200
        starts = chapter["audio"]["starts"]
        for item in player.items:
            if item["chapter"] == chapter["number"] and item["origin"] == "script":
                assert item["segment_version_id"] in starts
