import { beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError, type Api } from "./api";
import { playlist, question, settle, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import type { Playlist, Position } from "./types";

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

describe("waiting for the next part [M6.14]", () => {
  test("it says that it waits, and goes on without another tap", () => {
    session.play();
    finish(1);
    sound.onWait(true);
    expect(now()).toMatchObject({ problem: "waiting", playing: true });
    sound.onWait(false);
    expect(now()).toMatchObject({ problem: null, playing: true });
    finish(1);
    expect(sound.played).toEqual(["a:s1", "a:s2"]);
  });

  test("pausing while it waits keeps it paused when the audio arrives", () => {
    session.play();
    sound.onWait(true);
    session.pause();
    expect(now()).toMatchObject({ problem: null, playing: false });
    sound.onWait(false);
    expect([sound.playing, now().playing]).toEqual([false, false]);
  });
});

describe("a part that does not load [M6.14]", () => {
  test("the first failure reloads and goes on; the second pauses with Skip", async () => {
    session.play();
    fail();
    await settle();
    expect(api.playlist).toHaveBeenCalledOnce();
    expect(sound.playing).toBe(true);
    fail();
    await settle();
    expect(now()).toMatchObject({ problem: "failed", playing: false });
  });

  test("Skip goes on with the next file", async () => {
    session.play();
    fail();
    await settle();
    fail();
    await settle();
    session.skipPart();
    // Chapter 1 is one file, so the next part is chapter 2.
    expect([here(), sound.playing, now().problem]).toEqual([
      "c:s1",
      true,
      null,
    ]);
  });

  test("after the last file, Skip is the end", async () => {
    start(CHAPTER_2);
    session.play();
    fail();
    await settle();
    fail();
    await settle();
    session.skipPart();
    expect(now()).toMatchObject({ ended: true, playing: false });
  });
});

describe("services down [T-PLY-05] [PLY-005] [M6.14]", () => {
  test("audio goes on to the end, and the text of a question is kept", async () => {
    for (const call of [api.playlist, api.question, api.ask, api.saveProgress])
      call.mockRejectedValue(offline());
    session.play();
    const sent = await session.ask("What?");
    expect(sent).toBe(false);
    expect(now().notice).toMatchObject({
      kind: "failed",
      text: "What?",
      unsent: { text: "What?" },
    });
    for (let n = 0; n < 8; n++) {
      sound.finishLine();
      await clock.pass(1000);
    }
    expect(sound.played).toHaveLength(8);
    expect(now()).toMatchObject({ ended: true, problem: null });
  });

  test("when they stop after a question was sent, it goes on after 8 seconds", async () => {
    session.play();
    await session.ask("What?");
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

describe("other problems [M6.14]", () => {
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
    api.saveProgress.mockRejectedValue(noAccess());
    session.save();
    await settle();
    expect(now()).toMatchObject({ problem: "removed" });
    expect(sound.playing).toBe(true);
    expect(leave).toHaveBeenCalledOnce();
    finish(3);
    expect(sound.played).toEqual(["a:s1"]);
    const asked = api.ask.mock.calls.length;
    session.play();
    session.seek(4);
    session.skipPart();
    void session.ask("And now?");
    await clock.pass(60_000);
    expect([sound.playing, now().playing]).toEqual([false, false]);
    expect(now().problem).toBe("removed");
    expect(api.ask.mock.calls).toHaveLength(asked);
  });

  test("a file that is refused because access was removed says so", async () => {
    api.playlist.mockRejectedValue(noAccess());
    session.play();
    fail();
    await settle();
    expect(now()).toMatchObject({ problem: "removed", playing: false });
  });

  test("a refused microphone keeps playing, and is explained once [M6.14]", () => {
    session.play();
    session.microphoneRefused();
    expect(now()).toMatchObject({
      problem: "microphone",
      playing: true,
    });
    expect(sound.playing).toBe(true);
    session.dismissProblem();
    session.microphoneRefused();
    expect(now().problem).toBeNull();
    expect(sound.playing).toBe(true);
  });
});
