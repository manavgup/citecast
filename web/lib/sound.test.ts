import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { playlist } from "./samples";
import { TwoElements } from "./sound";
import { buildTimeline } from "./timeline";

/** An audio element a test can drive: time, play, pause, and the browser events. */
class Element extends EventTarget {
  static all: Element[] = [];
  static log: string[] = [];
  src = "";
  preload = "";
  paused = true;
  ended = false;
  error: object | null = null;
  currentTime = 0;
  duration = 60;
  playbackRate = 1;
  defaultPlaybackRate = 1;
  preservesPitch = true;
  playsInline = false;
  private begin = () => {};
  constructor() {
    super();
    Element.all.push(this);
  }
  setAttribute(name: string, value: string) {
    if (name === "playsinline") this.playsInline = value !== "false";
  }
  play() {
    this.paused = false;
    this.ended = false;
    Element.log.push(`play ${file(this.src)}`);
    return new Promise<void>((resolve) => (this.begin = resolve));
  }
  pause() {
    if (!this.paused) Element.log.push(`pause ${file(this.src)}`);
    this.paused = true;
    this.dispatchEvent(new Event("pause"));
  }
  load() {}
  removeAttribute() {
    this.src = "";
  }
  /** The browser has enough to play. */
  async heard() {
    this.begin();
    this.dispatchEvent(new Event("playing"));
    await vi.advanceTimersByTimeAsync(0);
  }
  /** Moves the clock and tells the scheduler, as a browser does while sound plays. */
  async hear(time: number) {
    this.currentTime = time;
    this.dispatchEvent(new Event("timeupdate"));
    await vi.advanceTimersByTimeAsync(0);
  }
}

const file = (src: string) =>
  src
    .replace(/^blob:/, "")
    .replace(/^\/api/, "")
    .split("?")[0] ?? src;
// An answer after a:s1 makes four files of 1 s, between two parts of chapter 1.
const { lines } = buildTimeline(playlist([{ id: "q", after: ["a", 1] }]));
let sound: TwoElements;
let waits: boolean[];
let load: ReturnType<typeof vi.fn>;
const active = () => Element.all.find((one) => !one.paused);
const spare = () => Element.all.find((one) => one.paused);
const asked = () => load.mock.calls.map(([url]) => String(url).split("?")[0]);

beforeEach(() => {
  vi.useFakeTimers();
  Element.all = [];
  Element.log = [];
  vi.stubGlobal("Audio", Element);
  URL.createObjectURL = vi.fn(() => `blob:${asked().at(-1)}`);
  URL.revokeObjectURL = vi.fn();
  load = vi.fn(async () => ({ ok: true, blob: async () => new Blob() }));
  vi.stubGlobal("fetch", load);
  waits = [];
  sound = new TwoElements();
  sound.onWait = (waiting) => waits.push(waiting);
  sound.setLines(lines, 0, false);
});
afterEach(() => {
  sound.close();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("scheduler with one file for each chapter [M5.5]", () => {
  test("a chapter's script plays in one file without a stop [T-PLY-07] [M5.5]", async () => {
    const chapter = buildTimeline(playlist()).lines;
    sound.setLines(chapter, 0, false);
    sound.play();
    await active()?.heard();
    expect(file(active()?.src ?? "")).toBe("/files/one");
    expect(Element.all.every((one) => one.playsInline)).toBe(true);
    // Through every sentence of chapter 1. The same element keeps the file.
    for (const line of chapter.filter((one) => one.chapter === 1)) {
      await active()?.hear(line.end - 0.01);
      expect(sound.heard.index).toBe(chapter.indexOf(line));
      expect(file(active()?.src ?? "")).toBe("/files/one");
    }
    expect(Element.log.filter((one) => one.startsWith("pause"))).toEqual([]);
  });

  test("playback leaves the chapter file only for an answer, then returns to the same place [M5.5]", async () => {
    sound.play();
    await active()?.heard();
    const split = lines[0]!;
    expect(split.key).toBe("a:s1");
    await active()?.hear(split.end);
    await vi.advanceTimersByTimeAsync(50);
    await active()?.heard();
    expect(sound.heard.index).toBe(1);
    expect(lines[1]?.key).toBe("q-ack:s1");
    expect(active()?.src).toContain("/files/q-ack");
    // The rest of the answer, then back into the chapter file at a:s2.
    for (let n = 1; n < 4; n++) {
      const line = lines[n]!;
      await active()?.hear(line.end);
      await vi.advanceTimersByTimeAsync(50);
      await active()?.heard();
    }
    expect(lines[sound.heard.index]?.key).toBe("a:s2");
    expect(file(active()?.src ?? "")).toBe("/files/one");
    expect(active()?.currentTime).toBeCloseTo(lines[4]!.start);
  });

  test("a join starts the next file before the last one is paused [T-PLY-07]", async () => {
    const chapter = buildTimeline(playlist()).lines;
    sound.setLines(chapter, 0, false);
    sound.play();
    await active()?.heard();
    const last = chapter.findLast((line) => line.chapter === 1)!;
    Element.log = [];
    await active()?.hear(last.end);
    await vi.advanceTimersByTimeAsync(50);
    const play = Element.log.findIndex((one) =>
      one.startsWith("play /files/c"),
    );
    const pause = Element.log.findIndex((one) =>
      one.startsWith("pause /files/one"),
    );
    expect(play).toBeGreaterThanOrEqual(0);
    expect(pause).toBeGreaterThan(play);
    expect(active()?.src).toContain("/files/c");
  });

  test("the spare element is ready with the next file before the join [M5.5]", async () => {
    sound.play();
    await active()?.heard();
    expect(spare()?.src).toContain("/files/q-ack");
    expect(spare()?.currentTime).toBeCloseTo(lines[1]!.start);
  });
});

describe("hidden tab [T-PLY-15] [PLY-018]", () => {
  test("a hidden tab still stops at a split when timers are slowed", async () => {
    sound.play();
    await active()?.heard();
    Object.defineProperty(document, "hidden", {
      configurable: true,
      get: () => true,
    });
    // Background tabs often freeze timers. The audio clock still moves.
    vi.clearAllTimers();
    const split = lines[0]!;
    await active()?.hear(split.end + 0.02);
    expect(lines[sound.heard.index]?.key).toBe("q-ack:s1");
    expect(active()?.src).toContain("/files/q-ack");
  });
});

describe("waiting for audio [M5.6]", () => {
  test("a short wait is not told, a longer one is, until it is heard", async () => {
    sound.play();
    await vi.advanceTimersByTimeAsync(200);
    expect(waits).toEqual([]);
    await vi.advanceTimersByTimeAsync(200);
    expect(waits).toEqual([true]);
    await active()?.heard();
    expect(waits.at(-1)).toBe(false);
  });

  test("playing when it plays already is not a wait", async () => {
    sound.play();
    await active()?.heard();
    waits = [];
    // The browser says nothing new, because nothing changed.
    active()!.play = () => Promise.resolve();
    sound.play();
    await vi.advanceTimersByTimeAsync(400);
    expect(waits).not.toContain(true);
  });

  test("running out in the middle of a line is told", async () => {
    sound.play();
    await active()?.heard();
    waits = [];
    active()?.dispatchEvent(new Event("waiting"));
    await vi.advanceTimersByTimeAsync(400);
    expect(waits).toEqual([true]);
    await active()?.heard();
    expect(waits.at(-1)).toBe(false);
  });

  test("pausing ends the wait, and closing tells nothing more", async () => {
    sound.play();
    await vi.advanceTimersByTimeAsync(400);
    sound.pause();
    expect(waits).toEqual([true, false]);
    sound.play();
    sound.close();
    await vi.advanceTimersByTimeAsync(1000);
    expect(waits).toEqual([true, false]);
  });
});

describe("loading ahead [M5.6]", () => {
  test("the files of the next 30 seconds are loaded in order, one at a time", async () => {
    const done: (() => void)[] = [];
    load.mockImplementation(
      () =>
        new Promise((resolve) =>
          done.push(() => resolve({ ok: true, blob: async () => new Blob() })),
        ),
    );
    sound.play();
    await active()?.heard();
    // The spare element has the next file, q-ack, so the one after it comes first.
    expect(asked()).toEqual(["/api/files/q-answer"]);
    done[0]?.();
    await vi.advanceTimersByTimeAsync(0);
    expect(asked()).toEqual(["/api/files/q-answer", "/api/files/q-bridge"]);
  });

  test("a file that was loaded ahead is played without the network", async () => {
    sound.play();
    await active()?.heard();
    sound.go(2, 0);
    expect(active()?.src).toBe("blob:/api/files/q-answer");
  });

  test("nothing further away than 30 seconds at the current speed", async () => {
    // 80 lines of 1 s, each in its own file.
    const far = Array.from({ length: 80 }, (_, n) => ({
      ...lines[1]!,
      key: `${n}`,
      url: `/files/${n}?signature=1`,
      file: `/files/${n}`,
      at: n,
    }));
    sound.setLines(far, 0, false);
    sound.play();
    await active()?.heard();
    await vi.advanceTimersByTimeAsync(0);
    expect(asked().at(-1)).toBe("/api/files/29");
    load.mockClear();
    sound.setRate(2);
    sound.go(0, 0);
    await active()?.heard();
    await vi.advanceTimersByTimeAsync(0);
    expect(asked().at(-1)).toBe("/api/files/59");
  });

  test("the next file does not hold up a long one that is playing", async () => {
    // A minute in one file, and then another file.
    const long = Array.from({ length: 61 }, (_, n) => ({
      ...lines[0]!,
      key: `${n}`,
      file: n < 60 ? "/files/long" : "/files/next",
      url: n < 60 ? "/files/long" : "/files/next",
      start: n % 60,
      end: (n % 60) + 1,
      at: n,
    }));
    sound.setLines(long, 0, false);
    sound.play();
    await active()?.heard();
    expect(spare()?.src).toBe("");
    active()!.currentTime = 29.5;
    await vi.advanceTimersByTimeAsync(100);
    expect(spare()?.src).toBe("");
    active()!.currentTime = 31.5;
    await vi.advanceTimersByTimeAsync(100);
    expect(spare()?.src).toBe("/api/files/next");
  });

  test("a file that fails is asked for again at the next line, not at once", async () => {
    load.mockRejectedValue(new Error("offline"));
    sound.play();
    await active()?.heard();
    await vi.advanceTimersByTimeAsync(500);
    expect(load).toHaveBeenCalledOnce();
  });

  test("what comes after the page has closed is not kept", async () => {
    let finish = () => {};
    load.mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = () => resolve({ ok: true, blob: async () => new Blob() });
        }),
    );
    sound.play();
    await active()?.heard();
    sound.close();
    finish();
    await vi.advanceTimersByTimeAsync(0);
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(load).toHaveBeenCalledOnce();
  });

  test("an element that failed gets the new address of the same file", () => {
    const again = playlist();
    const [part] = Element.all;
    sound.play();
    part!.error = {};
    part!.dispatchEvent(new Event("error"));
    again.chapters[0]!.audio!.url = "/files/one?signature=2";
    sound.setLines(buildTimeline(again).lines, 0, true);
    sound.play();
    expect(part!.src).toBe("/api/files/one?signature=2");
  });
});
