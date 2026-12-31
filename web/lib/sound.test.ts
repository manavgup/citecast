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
    return Promise.resolve();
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
  /** Moves the clock and tells the scheduler, as a browser does while sound plays. */
  async hear(time: number) {
    this.currentTime = time;
    this.dispatchEvent(new Event("timeupdate"));
    await vi.advanceTimersByTimeAsync(0);
  }
}

const file = (src: string) => src.replace(/^\/api/, "").split("?")[0] ?? src;
const active = () => Element.all.find((one) => !one.paused);
const spare = () => Element.all.find((one) => one.paused);

let sound: TwoElements;

beforeEach(() => {
  vi.useFakeTimers();
  Element.all = [];
  Element.log = [];
  vi.stubGlobal("Audio", Element);
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, blob: async () => new Blob() })),
  );
  URL.createObjectURL = vi.fn(() => "blob:ahead");
  URL.revokeObjectURL = vi.fn();
  sound = new TwoElements();
});
afterEach(() => {
  sound.close();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("scheduler with one file for each chapter [M5.5]", () => {
  test("a chapter's script plays in one file without a stop [T-PLY-07] [M5.5]", async () => {
    const { lines } = buildTimeline(playlist());
    sound.setLines(lines, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    expect(active()?.src).toBe("/api/files/one?signature=1");
    expect(Element.all.every((one) => one.playsInline)).toBe(true);
    // Through every sentence of chapter 1. The same element keeps the file.
    for (const line of lines.filter((one) => one.chapter === 1)) {
      await active()?.hear(line.end - 0.01);
      expect(sound.heard.index).toBe(lines.indexOf(line));
      expect(active()?.src).toBe("/api/files/one?signature=1");
    }
    expect(Element.log.filter((one) => one.startsWith("pause"))).toEqual([]);
  });

  test("playback leaves the chapter file only for an answer, then returns to the same place [M5.5]", async () => {
    const asked = [{ id: "q", after: ["a", 1] as [string, number] }];
    const { lines } = buildTimeline(playlist(asked));
    sound.setLines(lines, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    const split = lines[0]!;
    expect(split.key).toBe("a:s1");
    await active()?.hear(split.end);
    await vi.advanceTimersByTimeAsync(50);
    expect(sound.heard.index).toBe(1);
    expect(lines[1]?.key).toBe("q-ack:s1");
    expect(active()?.src).toContain("/files/q-ack");
    // The rest of the answer, then back into the chapter file at a:s2.
    for (let n = 1; n < 4; n++) {
      const line = lines[n]!;
      await active()?.hear(line.end);
      await vi.advanceTimersByTimeAsync(50);
    }
    expect(lines[sound.heard.index]?.key).toBe("a:s2");
    // Loading ahead may already hold the chapter file in this browser (M5.6).
    expect(
      active()?.src === "/api/files/one?signature=1" ||
        active()?.src.startsWith("blob:"),
    ).toBe(true);
    expect(active()?.currentTime).toBeCloseTo(lines[4]!.start);
  });

  test("a join starts the next file before the last one is paused [T-PLY-07]", async () => {
    const { lines } = buildTimeline(playlist());
    sound.setLines(lines, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    const last = lines.findLast((line) => line.chapter === 1)!;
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
    const asked = [{ id: "q", after: ["a", 1] as [string, number] }];
    const { lines } = buildTimeline(playlist(asked));
    sound.setLines(lines, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    expect(spare()?.src).toContain("/files/q-ack");
    expect(spare()?.currentTime).toBeCloseTo(lines[1]!.start);
  });
});

describe("hidden tab [T-PLY-15] [PLY-018]", () => {
  test("a hidden tab still stops at a split when timers are slowed", async () => {
    const asked = [{ id: "q", after: ["a", 1] as [string, number] }];
    const { lines } = buildTimeline(playlist(asked));
    sound.setLines(lines, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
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
  test("a short wait is not told, a longer one is, until it is heard [M5.6]", async () => {
    const waits: boolean[] = [];
    sound.onWait = (waiting) => waits.push(waiting);
    const { lines } = buildTimeline(playlist());
    sound.setLines(lines, 0, false);
    const pending: (() => void)[] = [];
    Element.all.forEach((one) => {
      one.play = () => {
        one.paused = false;
        return new Promise<void>((resolve) => pending.push(resolve));
      };
    });
    sound.play();
    await vi.advanceTimersByTimeAsync(200);
    expect(waits).toEqual([]);
    await vi.advanceTimersByTimeAsync(200);
    expect(waits).toEqual([true]);
    pending[0]?.();
    Element.all.find((one) => !one.paused)?.dispatchEvent(new Event("playing"));
    await vi.advanceTimersByTimeAsync(0);
    expect(waits.at(-1)).toBe(false);
  });

  test("running out in the middle of a line is told [M5.6]", async () => {
    const waits: boolean[] = [];
    sound.onWait = (waiting) => waits.push(waiting);
    const { lines } = buildTimeline(playlist());
    sound.setLines(lines, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    waits.length = 0;
    active()?.dispatchEvent(new Event("waiting"));
    await vi.advanceTimersByTimeAsync(400);
    expect(waits).toEqual([true]);
    active()?.dispatchEvent(new Event("playing"));
    await vi.advanceTimersByTimeAsync(0);
    expect(waits.at(-1)).toBe(false);
  });

  test("pausing ends the wait, and closing tells nothing more [M5.6]", async () => {
    const waits: boolean[] = [];
    sound.onWait = (waiting) => waits.push(waiting);
    const { lines } = buildTimeline(playlist());
    sound.setLines(lines, 0, false);
    Element.all.forEach((one) => {
      one.play = () => {
        one.paused = false;
        return new Promise(() => {});
      };
    });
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
  test("the files of the next 30 seconds are loaded in order, one at a time [M5.6]", async () => {
    const load = vi.mocked(fetch);
    const done: (() => void)[] = [];
    load.mockImplementation(
      () =>
        new Promise((resolve) =>
          done.push(() =>
            resolve({ ok: true, blob: async () => new Blob() } as Response),
          ),
        ),
    );
    const asked = [{ id: "q", after: ["a", 1] as [string, number] }];
    const { lines } = buildTimeline(playlist(asked));
    sound.setLines(lines, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    const urls = () =>
      load.mock.calls.map(([url]) => String(url).split("?")[0]);
    // The spare element has the next file, q-ack, so the one after it comes first.
    expect(urls()).toEqual(["/api/files/q-answer"]);
    done[0]?.();
    await vi.advanceTimersByTimeAsync(0);
    expect(urls()).toEqual(["/api/files/q-answer", "/api/files/q-bridge"]);
  });

  test("a file that was loaded ahead is played without the network [M5.6]", async () => {
    const asked = [{ id: "q", after: ["a", 1] as [string, number] }];
    const { lines } = buildTimeline(playlist(asked));
    sound.setLines(lines, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(0);
    sound.go(2, 0);
    expect(active()?.src).toBe("blob:ahead");
  });

  test("nothing further away than 30 seconds at the current speed [M5.6]", async () => {
    const load = vi.mocked(fetch);
    const { lines } = buildTimeline(playlist());
    const far = Array.from({ length: 80 }, (_, n) => ({
      ...lines[1]!,
      key: `${n}`,
      url: `/files/${n}?signature=1`,
      file: `/files/${n}`,
      at: n,
      start: 0,
      end: 1,
    }));
    sound.setLines(far, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    for (let n = 0; n < 40; n++) await vi.advanceTimersByTimeAsync(0);
    const asked = () =>
      load.mock.calls.map(([url]) => String(url).split("?")[0]);
    expect(asked().at(-1)).toBe("/api/files/29");
    load.mockClear();
    sound.setRate(2);
    sound.go(0, 0);
    await vi.advanceTimersByTimeAsync(0);
    for (let n = 0; n < 70; n++) await vi.advanceTimersByTimeAsync(0);
    expect(asked().at(-1)).toBe("/api/files/59");
  });

  test("the next file does not hold up a long one that is playing [M5.6]", async () => {
    const { lines } = buildTimeline(playlist());
    const long = Array.from({ length: 61 }, (_, n) => ({
      ...lines[0]!,
      key: `${n}`,
      file: n < 60 ? "/files/long" : "/files/next",
      url: n < 60 ? "/files/long?signature=1" : "/files/next?signature=1",
      start: n % 60,
      end: (n % 60) + 1,
      at: n,
    }));
    sound.setLines(long, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    const spareSrc = () => Element.all.find((one) => one.paused)?.src;
    expect(spareSrc()).toBe("");
    active()!.currentTime = 29.5;
    await vi.advanceTimersByTimeAsync(100);
    expect(spareSrc()).toBe("");
    active()!.currentTime = 31.5;
    await vi.advanceTimersByTimeAsync(100);
    expect(spareSrc()).toBe("/api/files/next?signature=1");
  });

  test("an element that failed gets the new address of the same file [M5.6]", async () => {
    const again = playlist();
    const { lines } = buildTimeline(playlist());
    sound.setLines(lines, 0, false);
    sound.play();
    await vi.advanceTimersByTimeAsync(0);
    const [part] = Element.all;
    part!.error = {};
    part!.dispatchEvent(new Event("error"));
    again.chapters[0]!.audio!.url = "/files/one?signature=2";
    sound.setLines(buildTimeline(again).lines, 0, true);
    sound.play();
    expect(part!.src).toBe("/api/files/one?signature=2");
  });
});
