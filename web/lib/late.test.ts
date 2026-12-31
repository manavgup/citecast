import { beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError, type Api } from "./api";
import { playlist, question, settle, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import type { Playlist, Position, Question } from "./types";

// The listener is in chapter 2. Question q was asked after a:s1, and r after b:s2.
const Q = { id: "q", after: ["a", 1] as [string, number] };
const R = { id: "r", after: ["b", 2] as [string, number] };
const F = { ...Q, id: "f", parent: "q" };
const CHAPTER_2 = { segment_version_id: "c", sentence_id: "s1", word: 0 };

let sound: SilentSound;
let clock: TestClock;
let session: Session;
let server: { playlist: Playlist; question: Question };
let hear: (version: number) => void;
const api = {
  playlist: vi.fn(),
  question: vi.fn(),
  ask: vi.fn(),
  cancel: vi.fn(),
  retry: vi.fn(),
  saveProgress: vi.fn(async () => {}),
  follow: (_: string, __: number, onChange: typeof hear) => {
    hear = onChange;
    return () => {};
  },
};

const kind = () => session.read().notice?.kind;
const heard = () => {
  const { timeline, heard } = session.read();
  return timeline.lines[heard.index]?.key;
};
const finish = (count: number) => {
  for (let n = 0; n < count; n++) sound.finishLine();
};
const ready = (id: string, ...asked: (typeof Q)[]) => {
  server.playlist = playlist(asked, server.playlist.version + 1);
  server.question = question(id, "inserted");
};
/** The hosts say a reply that is not in the copy, until the test ends it. */
const reply = () => {
  const speech = { play: vi.fn(), pause: vi.fn(), stop: vi.fn() };
  session.say = () => speech;
  server.question = question("n", "not_covered", { text: "No." });
  server.question.say = [{ ...server.playlist.items[0]!, text: "No." }];
  return speech;
};
const start = (asked: (typeof Q)[], place: Position | null) => {
  server = {
    playlist: playlist(asked, 1),
    question: question("new", "preparing"),
  };
  sound = new SilentSound();
  clock = new TestClock();
  const given = api as unknown as Api;
  session = new Session(given, sound, server.playlist, "d", place, clock);
};
const offline = () => new ApiError(0, "offline", {});

beforeEach(() => {
  vi.resetAllMocks();
  api.playlist.mockImplementation(async () => server.playlist);
  api.question.mockImplementation(async () => server.question);
  api.ask.mockImplementation(async () => server.question.question_id);
  api.cancel.mockResolvedValue({ state: "cancelled" });
  api.retry.mockResolvedValue({});
  api.saveProgress.mockResolvedValue(undefined);
  start([Q], CHAPTER_2);
});

describe("late answers [M5.4]", () => {
  test("a second one that arrives during the first is offered, not lost", async () => {
    session.play();
    void session.ask("R?");
    sound.finishLine();
    await clock.pass(9000);
    session.playLate("q");
    ready("r", Q, R);
    await clock.pass(5000);
    expect(kind()).toBe("ready");
    finish(2);
    expect(heard()).toBe("c:s2");
    expect(sound.playing).toBe(true);
  });

  test("cancelling a follow-up still ends where the listener was", async () => {
    session.play();
    session.playLate("q");
    void session.ask("F?");
    await settle();
    await session.cancel();
    finish(3);
    expect(sound.played).toEqual(["q-ack:s1", "q-answer:s1", "c:s1"]);
  });

  test("a follow-up that is refused still ends where the listener was", async () => {
    api.ask.mockRejectedValue(new ApiError(429, "too_many_waiting", {}));
    session.play();
    session.playLate("q");
    void session.ask("F?");
    await settle();
    expect(kind()).toBe("failed");
    finish(3);
    expect(sound.played).toEqual(["q-ack:s1", "q-answer:s1", "c:s1"]);
  });

  test("a follow-up that takes too long goes back first, and is then offered", async () => {
    session.play();
    session.playLate("q");
    void session.ask("F?");
    finish(2);
    await clock.pass(9000);
    expect([heard(), sound.playing]).toEqual(["c:s1", true]);
    ready("f", Q, F);
    await clock.pass(5000);
    expect(kind()).toBe("ready");
    finish(2);
    expect(sound.played.slice(2)).toEqual(["c:s1", "c:s2"]);
  });

  test("an offer stays while another question is prepared, and both can be reached", async () => {
    start([], CHAPTER_2);
    session.play();
    server.question = question("q", "preparing");
    void session.ask("Q?");
    void session.ask("R?");
    session.seek(7.5);
    ready("q", Q);
    api.ask.mockImplementationOnce(async () => {
      server.question = question("r", "preparing");
      return "r";
    });
    await clock.pass(1000);
    expect(session.read().notice).toMatchObject({
      kind: "ready",
      question: "q",
    });
    ready("r", Q, R);
    await clock.pass(5000);
    expect(session.read().notice).toMatchObject({ question: "q" });
    session.dismiss();
    expect(session.read().notice).toMatchObject({
      kind: "ready",
      question: "r",
    });
    session.dismiss();
    expect(kind()).toBeUndefined();
  });

  test("removing a late answer while it plays goes back to where the listener was", async () => {
    session.play();
    session.playLate("q");
    server.playlist = playlist([], 2);
    hear(2);
    await settle();
    expect([heard(), sound.playing]).toEqual(["c:s1", true]);
  });
});

describe("while it looks for an answer [M5.4]", () => {
  test("seeking plays from there, without pressing Play", async () => {
    session.play();
    void session.ask("What?");
    sound.finishLine();
    expect([kind(), sound.playing]).toEqual(["checking", false]);
    session.skip(-5);
    expect([kind(), sound.playing]).toEqual(["later", true]);
  });

  test("a question whose place was removed is asked where the listener is", async () => {
    api.ask.mockRejectedValueOnce(new ApiError(409, "anchor_not_found", {}));
    session.play();
    void session.ask("What?");
    server.playlist = playlist([], 2);
    await settle();
    expect(api.ask).toHaveBeenCalledTimes(2);
    expect(api.ask.mock.calls[1]?.[1]).toMatchObject({ branch_version: 2 });
  });

  test("a retry that fails does not touch a question asked meanwhile", async () => {
    let refuse = () => {};
    api.retry.mockImplementation(
      () => new Promise((_, reject) => (refuse = () => reject(offline()))),
    );
    session.play();
    void session.retry("old", "Old?");
    await session.cancel();
    void session.ask("New?");
    refuse();
    await settle();
    expect(kind()).toBe("next");
    ready("new", Q, { id: "new", after: ["c", 1] });
    await clock.pass(1000);
    finish(2);
    expect(sound.played).toEqual(["c:s1", "new-ack:s1"]);
  });
});

describe("changes from elsewhere [M3.10] [M5.2]", () => {
  test("a change during a question is loaded", async () => {
    session.play();
    void session.ask("What?");
    server.playlist = playlist([Q, R], 2);
    hear(2);
    server.question = question("new", "failed");
    await clock.pass(1000);
    expect(session.read().playlist.version).toBe(2);
  });

  test("a load that fails is tried again until it works", async () => {
    server.playlist = playlist([Q, R], 2);
    api.playlist
      .mockRejectedValueOnce(offline())
      .mockRejectedValueOnce(offline());
    hear(2);
    await clock.pass(5000);
    expect(session.read().playlist.version).toBe(2);
    expect(api.playlist).toHaveBeenCalledTimes(3);
  });

  test("an older playlist that arrives last is ignored", async () => {
    let old = () => {};
    const second = playlist([Q, R], 2);
    api.playlist.mockImplementationOnce(
      () => new Promise((resolve) => (old = () => resolve(second))),
    );
    hear(2);
    server.playlist = playlist([R], 3);
    hear(3);
    await settle();
    old();
    await settle();
    expect(session.read().playlist.version).toBe(3);
  });

  test("a change after the end does not stop Play from starting again", async () => {
    session.play();
    finish(2);
    expect(session.read().ended).toBe(true);
    server.playlist = playlist([Q, R], 2);
    hear(2);
    await settle();
    expect(session.read().ended).toBe(true);
    session.play();
    expect([heard(), sound.playing]).toEqual(["a:s1", true]);
  });

  test("a file that fails keeps what the listener did while it loaded", async () => {
    session.play();
    sound.playing = false;
    sound.onTrouble("load", true);
    session.seek(1.2);
    session.pause();
    await settle();
    expect(sound.playing).toBe(false);
    expect(session.time()).toBeCloseTo(1.2);
  });

  test("a line in another voice goes on at the same word", async () => {
    const place = { segment_version_id: "c", sentence_id: "s1", word: 1 };
    start([], place);
    session.play();
    const other = playlist([], 2);
    const render = other.items.at(-1)?.render;
    if (!render) throw new Error("No audio");
    render.url = "/files/c-other?signature=1";
    render.sentences[0]!.words[1] = [700, 1000];
    server.playlist = other;
    hear(2);
    await settle();
    // The current segment finishes in the old voice (ES-01 section 5).
    expect(sound.heard.time).toBeCloseTo(0.5);
    expect(session.read().heard.word).toBe(1);
    session.pause();
    await clock.pass(1);
    expect(sound.heard.time).toBeCloseTo(0.7);
    expect(session.read().heard.word).toBe(1);
  });
});

describe("what a second review found [M5.4]", () => {
  test("each question that was not sent can be sent again by itself", async () => {
    api.ask.mockRejectedValue(offline());
    session.play();
    void session.ask("A?");
    void session.ask("B?");
    await settle();
    expect(session.read().notice).toMatchObject({ kind: "failed", text: "A?" });
    api.ask.mockReset();
    api.ask.mockResolvedValue("new");
    void session.retry(null, "A?");
    void session.retry(null, "B?");
    await settle();
    ready("new", Q, { id: "new", after: ["a", 2] });
    await clock.pass(1000);
    expect(api.ask.mock.calls.map((call) => call[1].text)).toEqual([
      "A?",
      "B?",
    ]);
  });

  test("after trying again, the notice goes away and the answer is offered", async () => {
    api.ask.mockRejectedValueOnce(offline());
    api.ask.mockRejectedValueOnce(offline());
    api.ask.mockRejectedValueOnce(offline());
    session.play();
    void session.ask("A?");
    await settle();
    expect(kind()).toBe("failed");
    void session.retry(null, "A?");
    await settle();
    expect(kind()).toBe("later");
    ready("new", Q, { id: "new", after: ["a", 2] });
    await clock.pass(1000);
    expect(kind()).toBe("ready");
  });

  test("a reply shows its reason, and playing an offer ends the reply first", async () => {
    session.play();
    server.question = question("q", "inserted");
    void session.retry("q", "Q?");
    await clock.pass(1000);
    expect(kind()).toBe("ready");
    const speech = reply();
    void session.ask("N?");
    sound.finishLine();
    await clock.pass(400);
    expect(kind()).toBe("not_covered");
    session.playLate("q");
    expect(speech.stop).toHaveBeenCalledOnce();
    sound.played = [];
    finish(3);
    expect(sound.played).toEqual(["q-ack:s1", "q-answer:s1", "c:s2"]);
  });

  test("cancelling a reply to a question asked while paused stays silent", async () => {
    const speech = reply();
    void session.ask("N?");
    await clock.pass(400);
    expect(session.read().playing).toBe(true);
    await session.cancel();
    expect(speech.stop).toHaveBeenCalledOnce();
    expect([sound.playing, session.read().playing]).toEqual([false, false]);
  });

  test("a question that fails after the page has closed starts nothing", async () => {
    let refuse = () => {};
    api.ask.mockImplementation(
      () => new Promise((_, reject) => (refuse = () => reject(new Error()))),
    );
    session.play();
    void session.ask("A?");
    sound.finishLine();
    session.close();
    refuse();
    await clock.pass(60_000);
    expect(sound.playing).toBe(false);
  });

  test("a file that loads after the page has closed starts nothing", async () => {
    session.play();
    sound.playing = false;
    sound.onTrouble("load", true);
    session.close();
    await settle();
    expect(sound.playing).toBe(false);
  });

  test("no more requests after the page has closed", async () => {
    let refuse = () => {};
    api.question.mockImplementation(
      () => new Promise((_, reject) => (refuse = () => reject(offline()))),
    );
    void session.ask("A?");
    await clock.pass(400);
    session.close();
    refuse();
    await clock.pass(60_000);
    expect(api.question).toHaveBeenCalledOnce();
  });

  test("pausing while it looks for an answer keeps it paused", async () => {
    session.play();
    void session.ask("A?");
    sound.finishLine();
    session.pause();
    ready("new", Q, { id: "new", after: ["c", 1] });
    await clock.pass(9000);
    expect(sound.playing).toBe(false);
  });

  test("during a late answer, the place that is saved is where the listener was", () => {
    session.play();
    session.playLate("q");
    api.saveProgress.mockClear();
    session.close();
    const saved = (api.saveProgress.mock.calls as unknown[][])[0]?.[1];
    expect(saved).toMatchObject({ position: CHAPTER_2 });
    expect((saved as { percent: number }).percent).toBeGreaterThan(70);
  });

  test("removing one answer keeps the offers of the others", async () => {
    const Z = { id: "z", after: ["a", 2] as [string, number] };
    server.playlist = playlist([Q, R, Z], 2);
    hear(2);
    await settle();
    session.play();
    for (const id of ["q", "r"]) {
      server.question = question(id, "inserted");
      void session.retry(id, "Again?");
      await clock.pass(1000);
    }
    Object.assign(api, { remove: vi.fn(async () => {}) });
    server.playlist = playlist([Q, R], 3);
    await session.remove("z");
    expect(session.read().notice).toMatchObject({
      kind: "ready",
      question: "q",
    });
    server.playlist = playlist([R], 4);
    await session.remove("q");
    expect(session.read().notice).toMatchObject({
      kind: "ready",
      question: "r",
    });
  });
});
