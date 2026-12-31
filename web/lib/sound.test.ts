import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { playlist } from "./samples";
import { TwoElements } from "./sound";
import { buildTimeline } from "./timeline";

/** An audio element that plays only when the test says that its file has loaded. */
class Element extends EventTarget {
  static all: Element[] = [];
  src = "";
  preload = "";
  paused = true;
  ended = false;
  error: object | null = null;
  currentTime = 0;
  playbackRate = 1;
  private begin = () => {};
  constructor() {
    super();
    Element.all.push(this);
  }
  play() {
    this.paused = false;
    return new Promise<void>((resolve) => (this.begin = resolve));
  }
  pause() {
    this.paused = true;
  }
  load() {}
  setAttribute() {}
  removeAttribute() {
    this.src = "";
  }
  /** The browser has enough to play. */
  async heard() {
    this.begin();
    this.dispatchEvent(new Event("playing"));
    await vi.advanceTimersByTimeAsync(0);
  }
}

// An answer after a:s1 makes four files of 1 s, between two parts of chapter 1.
const { lines } = buildTimeline(playlist([{ id: "q", after: ["a", 1] }]));
let sound: TwoElements;
let waits: boolean[];
let load: ReturnType<typeof vi.fn>;
const active = () => Element.all.find((one) => !one.paused);
const asked = () => load.mock.calls.map(([url]) => String(url).split("?")[0]);

beforeEach(() => {
  vi.useFakeTimers();
  Element.all = [];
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
    const spare = () => Element.all.find((one) => one.paused)?.src;
    expect(spare()).toBe("");
    active()!.currentTime = 29.5;
    await vi.advanceTimersByTimeAsync(100);
    expect(spare()).toBe("");
    active()!.currentTime = 31.5;
    await vi.advanceTimersByTimeAsync(100);
    expect(spare()).toBe("/api/files/next");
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

test("however often it is asked to look, there is one clock loop [M5.5]", async () => {
  let moves = 0;
  sound.onMove = () => (moves += 1);
  sound.play();
  await active()?.heard();
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
  for (let n = 0; n < 200; n++)
    active()?.dispatchEvent(new Event("timeupdate"));
  hidden.mockRestore();
  const timers = vi.getTimerCount();
  expect(timers).toBeLessThan(5);
  moves = 0;
  await vi.advanceTimersByTimeAsync(200);
  expect(moves).toBeLessThan(30);
});
