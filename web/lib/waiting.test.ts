import { beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError, type Api } from "./api";
import { playlist, question, settle, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import type { Playlist, Position } from "./types";

const Q = { id: "q", after: ["a", 1] as [string, number] };
const CHAPTER_2 = { segment_version_id: "c", sentence_id: "s1", word: 0 };
const offline = () => new ApiError(0, "offline", {});
const noAccess = () => new ApiError(404, "not_found", {});

let sound: SilentSound;
let clock: TestClock;
let session: Session;
let copy: Playlist;
let leave: ReturnType<typeof vi.fn>;
const api = {
  playlist: vi.fn(),
  question: vi.fn(),
  ask: vi.fn(),
  cancel: vi.fn(),
  retry: vi.fn(),
  remove: vi.fn(),
  saveProgress: vi.fn(),
  follow: () => leave,
};

const start = (asked: (typeof Q)[] = [], place: Position | null = null) => {
  copy = playlist(asked);
  sound = new SilentSound();
  clock = new TestClock();
  const given = api as unknown as Api;
  session = new Session(given, sound, copy, "d", place, clock);
};
const now = () => session.read();
const here = () => now().timeline.lines[now().heard.index]?.key;
const finish = (count: number) => {
  for (let n = 0; n < count; n++) sound.finishLine();
};
/** What the real sound does when a file does not load. */
const fail = () => {
  const { playing } = sound;
  sound.pause();
  sound.onMove(sound.heard);
  sound.onTrouble("load", playing);
};

beforeEach(() => {
  vi.resetAllMocks();
  leave = vi.fn();
  api.playlist.mockImplementation(async () => copy);
  api.question.mockImplementation(async () => question("q", "preparing"));
  api.ask.mockResolvedValue("q");
  api.cancel.mockResolvedValue({ state: "cancelled" });
  api.saveProgress.mockResolvedValue(undefined);
  start();
});

describe("slow network [M5.6]", () => {
  test("it says that it waits, and goes on without another tap", () => {
    session.play();
    finish(1);
    sound.setSlow(true);
    expect(now()).toMatchObject({ problem: "waiting", playing: true });
    finish(1);
    expect(here()).toBe("a:s2");
    sound.setSlow(false);
    expect(now()).toMatchObject({ problem: null, playing: true });
    finish(1);
    expect(sound.played).toEqual(["a:s1", "a:s2"]);
  });

  test("pausing while it waits keeps it paused when the audio arrives", () => {
    session.play();
    sound.setSlow(true);
    session.pause();
    expect(now()).toMatchObject({ problem: null, playing: false });
    sound.setSlow(false);
    expect([sound.playing, now().playing]).toEqual([false, false]);
  });

  test("a question asked while it waits is still next, and its text stays", async () => {
    session.play();
    sound.setSlow(true);
    void session.ask("What?");
    await settle();
    expect(now()).toMatchObject({
      problem: "waiting",
      notice: { kind: "next", text: "What?" },
    });
    sound.setSlow(false);
    finish(1);
    expect(now().notice?.kind).toBe("checking");
  });
});

describe("expired addresses and failing files [M5.6]", () => {
  test("an expired address is replaced once, and it goes on by itself", async () => {
    let load = () => {};
    api.playlist.mockImplementation(
      () => new Promise((resolve) => (load = () => resolve(copy))),
    );
    session.play();
    finish(1);
    fail();
    expect(now()).toMatchObject({ problem: "waiting", playing: true });
    load();
    await settle();
    expect(api.playlist).toHaveBeenCalledOnce();
    expect(now()).toMatchObject({ problem: null, playing: true });
    expect([here(), sound.playing]).toEqual(["a:s2", true]);
  });

  test("addresses that expire again later are replaced again", async () => {
    session.play();
    fail();
    await settle();
    finish(4);
    fail();
    await settle();
    expect(now()).toMatchObject({ problem: null, playing: true });
    expect(here()).toBe("b:s2");
  });

  test("a second failure is told, however slowly it comes", async () => {
    session.play();
    fail();
    await clock.pass(60_000);
    fail();
    await settle();
    expect(now()).toMatchObject({ problem: "failed", playing: false });
    // Trying again gives it two more tries.
    session.play();
    expect(now().problem).toBeNull();
    fail();
    await settle();
    expect(sound.playing).toBe(true);
  });

  test("it is tried again even if new addresses cannot be loaded", async () => {
    api.playlist.mockRejectedValue(offline());
    session.play();
    fail();
    await settle();
    expect(sound.playing).toBe(true);
  });

  test.each([
    ["pausing", () => session.pause(), false, "a:s1"],
    ["seeking", () => session.seek(4.2), true, "b:s2"],
    [
      "pausing and playing",
      () => (session.pause(), session.play()),
      true,
      "a:s1",
    ],
  ])("%s while it loads is kept", async (_, act, playing, place) => {
    session.play();
    fail();
    act();
    await settle();
    expect([sound.playing, now().playing, here()]).toEqual([
      playing,
      playing,
      place,
    ]);
    expect(now().problem).toBeNull();
  });

  test("nothing starts after the page has closed", async () => {
    session.play();
    fail();
    session.close();
    await clock.pass(60_000);
    expect(sound.playing).toBe(false);
  });
});

describe("skipping a part that does not load [M5.6]", () => {
  const broken = async () => {
    fail();
    await settle();
    fail();
    await settle();
    expect(now().problem).toBe("failed");
  };

  test("it goes on with the next file", async () => {
    session.play();
    await broken();
    session.skipPart();
    expect([here(), sound.playing]).toEqual(["c:s1", true]);
    expect(now().problem).toBeNull();
  });

  test("after the last file it is the end", async () => {
    start([], CHAPTER_2);
    session.play();
    await broken();
    session.skipPart();
    expect(now()).toMatchObject({ ended: true, playing: false });
    session.play();
    expect([here(), sound.playing]).toEqual(["a:s1", true]);
  });

  test("in a late answer it still ends where the listener was", async () => {
    start([Q], CHAPTER_2);
    session.play();
    session.playLate("q");
    await broken();
    session.skipPart();
    expect([here(), sound.playing]).toEqual(["q-answer:s1", true]);
    await broken();
    session.skipPart();
    expect([here(), sound.playing]).toEqual(["c:s1", true]);
  });

  test("before an answer it counts as the end of the sentence", async () => {
    session.play();
    void session.ask("What?");
    await broken();
    session.skipPart();
    expect(now().notice?.kind).toBe("checking");
    expect(sound.playing).toBe(false);
    copy = playlist([Q], 2);
    api.question.mockResolvedValue(question("q", "inserted"));
    await clock.pass(1000);
    expect([here(), sound.playing]).toEqual(["q-ack:s1", true]);
  });
});

describe("services down [M6.19] [T-PLY-05]", () => {
  test("audio goes on to the end, and the text of a question is kept", async () => {
    for (const call of [api.playlist, api.question, api.ask, api.saveProgress])
      call.mockRejectedValue(offline());
    session.play();
    void session.ask("What?");
    await settle();
    expect(now().notice).toMatchObject({ kind: "failed", text: "What?" });
    for (let n = 0; n < 8; n++) {
      sound.finishLine();
      await clock.pass(1000);
    }
    expect(sound.played).toHaveLength(8);
    expect(now()).toMatchObject({ ended: true, problem: null });
  });

  test("when they stop after a question was sent, it goes on after 8 seconds", async () => {
    session.play();
    void session.ask("What?");
    await settle();
    for (const call of [api.playlist, api.question, api.saveProgress])
      call.mockRejectedValue(new ApiError(500, "failed", {}));
    finish(1);
    await clock.pass(8500);
    expect(now().notice?.kind).toBe("later");
    finish(7);
    expect(sound.played).toHaveLength(8);
    expect(now().ended).toBe(true);
  });
});

describe("other problems [M6.19]", () => {
  test("when the browser blocks the sound, it does not seem to play", () => {
    session.play();
    sound.playing = false;
    sound.onTrouble("blocked", true);
    expect(now()).toMatchObject({ problem: "blocked", playing: false });
    session.play();
    expect(now()).toMatchObject({ problem: null, playing: true });
  });

  test("without access, the line that plays ends, and then nothing starts", async () => {
    session.play();
    void session.ask("What?");
    api.saveProgress.mockRejectedValue(noAccess());
    session.save();
    await settle();
    expect(now()).toMatchObject({ problem: "removed", notice: null });
    expect(sound.playing).toBe(true);
    expect(leave).toHaveBeenCalledOnce();
    finish(3);
    expect(sound.played).toEqual(["a:s1"]);
    const asked = api.ask.mock.calls.length;
    const saved = api.saveProgress.mock.calls.length;
    session.play();
    session.seek(4);
    session.hearOriginal(true);
    session.skipPart();
    void session.ask("And now?");
    await clock.pass(60_000);
    expect([sound.playing, now().playing]).toEqual([false, false]);
    expect(now().problem).toBe("removed");
    expect(api.ask.mock.calls).toHaveLength(asked);
    expect(api.saveProgress.mock.calls).toHaveLength(saved);
  });

  test("without access, nothing follows what the hosts say outside the copy", async () => {
    let end = () => {};
    session.say = (_, __, done) => {
      end = done;
      return { play: vi.fn(), pause: vi.fn(), stop: vi.fn() };
    };
    const no = question("q", "not_covered", { text: "No." });
    no.say = [{ ...copy.items[0]!, text: "No." }];
    api.question.mockResolvedValue(no);
    session.play();
    void session.ask("What?");
    finish(1);
    await clock.pass(400);
    api.saveProgress.mockRejectedValue(noAccess());
    session.save();
    await settle();
    expect(now()).toMatchObject({ problem: "removed", playing: true });
    end();
    expect([sound.playing, now().playing]).toEqual([false, false]);
  });

  test("a file that is refused because access was removed says so", async () => {
    api.playlist.mockRejectedValue(noAccess());
    session.play();
    fail();
    await settle();
    expect(now()).toMatchObject({ problem: "removed", playing: false });
    expect(sound.playing).toBe(false);
  });
});

describe("loading the copy again", () => {
  test("refresh keeps the word, in a file with other times", async () => {
    const place = { segment_version_id: "c", sentence_id: "s1", word: 1 };
    start([], place);
    session.play();
    // The same version, because audio that is ready does not change the copy.
    copy = playlist();
    const render = copy.items.at(-1)!.render!;
    render.url = "/files/other-voice?signature=1";
    render.sentences[0]!.words[1] = [700, 1000];
    await session.refresh();
    expect(now().heard.word).toBe(1);
    expect([sound.heard.time, sound.playing]).toEqual([0.7, true]);
  });

  test("nothing is loaded after the page has closed", async () => {
    session.close();
    await session.refresh();
    expect(api.playlist).not.toHaveBeenCalled();
  });
});
