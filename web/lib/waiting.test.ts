import { beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError, type Api } from "./api";
import { playlist, question, settle, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import type { Playlist, Position } from "./types";

const CHAPTER_2 = { segment_version_id: "c", sentence_id: "s1", word: 0 };
const offline = () => new ApiError(0, "offline", {});

let sound: SilentSound;
let clock: TestClock;
let session: Session;
let copy: Playlist;
const api = {
  playlist: vi.fn(),
  question: vi.fn(),
  ask: vi.fn(),
  cancel: vi.fn(),
  retry: vi.fn(),
  remove: vi.fn(),
  saveProgress: vi.fn(),
  follow: () => () => {},
};

const start = (place: Position | null = null) => {
  copy = playlist();
  sound = new SilentSound();
  clock = new TestClock();
  session = new Session(api as unknown as Api, sound, copy, "d", place, clock);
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
  api.playlist.mockImplementation(async () => copy);
  api.question.mockImplementation(async () => question("q", "preparing"));
  api.ask.mockResolvedValue("q");
  api.cancel.mockResolvedValue({ state: "cancelled" });
  api.saveProgress.mockResolvedValue(undefined);
  start();
});

describe("slow network [M5.6]", () => {
  test("it says that it waits, and goes on without another tap [M5.6]", () => {
    session.play();
    finish(1);
    sound.setSlow(true);
    expect(now()).toMatchObject({ waiting: true, playing: true });
    finish(1);
    expect(here()).toBe("a:s2");
    sound.setSlow(false);
    expect(now()).toMatchObject({ waiting: false, playing: true });
    finish(1);
    expect(sound.played).toEqual(["a:s1", "a:s2"]);
  });

  test("pausing while it waits keeps it paused when the audio arrives [M5.6]", () => {
    session.play();
    sound.setSlow(true);
    session.pause();
    expect(now()).toMatchObject({ waiting: false, playing: false });
    sound.setSlow(false);
    expect([sound.playing, now().playing]).toEqual([false, false]);
  });

  test("a question asked while it waits is still next, and its text stays [M5.6]", async () => {
    session.play();
    sound.setSlow(true);
    void session.ask("What?");
    await settle();
    expect(now()).toMatchObject({
      waiting: true,
      notice: { kind: "next", text: "What?" },
    });
    sound.setSlow(false);
    finish(1);
    expect(now().notice?.kind).toBe("checking");
  });
});

describe("audio still being made [M5.6]", () => {
  test("playback waits for the next part and continues without another tap [M5.6]", async () => {
    const unfinished = playlist();
    unfinished.items = unfinished.items.map((item) =>
      item.segment_version_id === "c" ? { ...item, render: null } : item,
    );
    copy = unfinished;
    session = new Session(api as unknown as Api, sound, copy, "d", null, clock);
    session.play();
    finish(6);
    expect(now()).toMatchObject({ waiting: true, ended: false, playing: true });
    expect(here()).toBe("b:s3");
    copy = playlist([], 2);
    await clock.pass(500);
    expect(now()).toMatchObject({ waiting: false, playing: true });
    expect(here()).toBe("c:s1");
  });
});

describe("expired addresses and failing files [M5.6]", () => {
  test("an expired address is replaced once, and it goes on by itself [M5.6]", async () => {
    let load = () => {};
    api.playlist.mockImplementation(
      () => new Promise((resolve) => (load = () => resolve(copy))),
    );
    session.play();
    finish(1);
    fail();
    expect(now()).toMatchObject({ waiting: true, playing: true });
    load();
    await settle();
    expect(api.playlist).toHaveBeenCalledOnce();
    expect(now()).toMatchObject({ waiting: false, playing: true });
    expect([here(), sound.playing]).toEqual(["a:s2", true]);
  });

  test("addresses that expire again later are replaced again [M5.6]", async () => {
    session.play();
    fail();
    await settle();
    finish(4);
    fail();
    await settle();
    expect(now()).toMatchObject({ waiting: false, playing: true });
    expect(here()).toBe("b:s2");
  });

  test("a second failure at the same place pauses [M5.6]", async () => {
    session.play();
    fail();
    await clock.pass(60_000);
    fail();
    await settle();
    expect(now()).toMatchObject({ playing: false });
    expect(now().notice?.kind).toBe("trouble");
    session.play();
    expect(now().notice?.kind).not.toBe("trouble");
    fail();
    await settle();
    expect(sound.playing).toBe(true);
  });

  test("it is tried again even if new addresses cannot be loaded [PLY-005] [M5.6]", async () => {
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
  ])("%s while it loads is kept [M5.6]", async (_, act, playing, place) => {
    session.play();
    fail();
    act();
    await settle();
    expect([sound.playing, now().playing, here()]).toEqual([
      playing,
      playing,
      place,
    ]);
  });

  test("nothing starts after the page has closed [M5.6]", async () => {
    session.play();
    fail();
    session.close();
    await clock.pass(60_000);
    expect(sound.playing).toBe(false);
  });
});

describe("services down [PLY-005] [T-PLY-05] [M5.6]", () => {
  test("loaded audio keeps playing to the end of the playlist [T-PLY-05] [PLY-005]", async () => {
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
    expect(now()).toMatchObject({ ended: true, waiting: false });
  });

  test("when they stop after a question was sent, it goes on after 8 seconds [T-PLY-05]", async () => {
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

describe("the listener's place during a wait [M5.6]", () => {
  test("it starts where this listener stopped, without playing", () => {
    start(CHAPTER_2);
    expect(here()).toBe("c:s1");
    expect(now().playing).toBe(false);
  });
});
