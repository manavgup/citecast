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
    expect(active()?.src).toBe("/api/files/one?signature=1");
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
