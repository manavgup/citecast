import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { TwoElements } from "./sound";
import type { Line } from "./timeline";

/** Fake provider: a tone at each word start, 200 ms of sound and 80 ms of gap. */
const WORD = 0.2;
const GAP = 0.08;
const STEP = WORD + GAP;
const SPEEDS = [0.75, 1, 1.5, 2] as const;
const WORDS = 500;

/** Its time runs by itself, like the sound card's, and not when the player asks. */
class ClockAudio {
  src = "";
  playbackRate = 1;
  private from = 0;
  private since = 0;
  get currentTime() {
    const run = this.paused ? 0 : performance.now() - this.since;
    return this.from + (run / 1000) * this.playbackRate;
  }
  set currentTime(time: number) {
    this.from = time;
    this.since = performance.now();
  }
  defaultPlaybackRate = 1;
  preservesPitch = true;
  paused = true;
  ended = false;
  error: MediaError | null = null;
  preload = "";
  private listeners = new Map<string, Set<() => void>>();

  play() {
    this.since = performance.now();
    this.paused = false;
    this.ended = false;
    return Promise.resolve();
  }
  pause() {
    this.from = this.currentTime;
    this.paused = true;
  }
  load() {}
  setAttribute() {}
  removeAttribute() {
    this.src = "";
  }
  addEventListener(name: string, run: () => void) {
    const set = this.listeners.get(name) ?? new Set();
    set.add(run);
    this.listeners.set(name, set);
  }
}

const audios: ClockAudio[] = [];

function episode(count: number): Line[] {
  const lines: Line[] = [];
  let at = 0;
  for (let n = 0; n < count; n += 5) {
    const words = Array.from(
      { length: Math.min(5, count - n) },
      (_, i) => `w${n + i}`,
    );
    const start = at;
    const wordStarts = words.map((_, i) => start + i * STEP);
    const end = start + words.length * STEP;
    lines.push({
      key: `tone:s${lines.length + 1}`,
      segment: "tone",
      sentence: `s${lines.length + 1}`,
      speaker: "host_a",
      origin: "script",
      chapter: 1,
      question: null,
      words,
      citations: [],
      url: "/files/tones",
      file: "/files/tones",
      start,
      end,
      wordStarts,
      at: start,
    });
    at = end;
  }
  return lines;
}

function toneStarts(
  lines: Line[],
): { line: Line; index: number; word: number; at: number }[] {
  return lines.flatMap((line, index) =>
    line.wordStarts.map((at, word) => ({ line, index, word, at })),
  );
}

beforeEach(() => {
  vi.useFakeTimers({
    toFake: [
      "setTimeout",
      "clearTimeout",
      "setInterval",
      "clearInterval",
      "requestAnimationFrame",
      "cancelAnimationFrame",
      "performance",
    ],
  });
  audios.length = 0;
  vi.stubGlobal(
    "Audio",
    class extends ClockAudio {
      constructor() {
        super();
        audios.push(this);
      }
    },
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("highlight stays with the spoken word [T-PLY-02] [PLY-002] [M6.5]", () => {
  test.each(SPEEDS)(
    "500 tones at %sx: the highlighted word is within 150 ms of the tone",
    async (rate) => {
      const lines = episode(WORDS);
      const tones = toneStarts(lines);
      expect(tones).toHaveLength(WORDS);
      const sound = new TwoElements();
      const shown = new Map<string, number>();
      sound.onMove = ({ index, word }) => {
        const key = `${index}:${word}`;
        if (!shown.has(key)) shown.set(key, performance.now());
      };
      sound.setLines(lines, 0, false);
      sound.setRate(rate);
      const start = performance.now();
      sound.play();
      await vi.advanceTimersByTimeAsync(((WORDS * STEP) / rate) * 1000);
      const late = tones.map(
        ({ index, word, at }) =>
          (shown.get(`${index}:${word}`) ?? Infinity) -
          (start + (at / rate) * 1000),
      );
      const close = late.filter((ms) => ms > -20 && ms <= 150);
      expect(close.length / WORDS).toBeGreaterThanOrEqual(0.95);
      expect(audios[0]?.playbackRate).toBe(rate);
      sound.close();
    },
    30_000,
  );
});
