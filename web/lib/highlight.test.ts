import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { TwoElements } from "./sound";
import { wordAt, type Line } from "./timeline";

/** Fake provider: a tone at each word start, 200 ms of sound and 80 ms of gap. */
const WORD = 0.2;
const GAP = 0.08;
const STEP = WORD + GAP;
const SPEEDS = [0.75, 1, 1.5, 2] as const;
const WORDS = 500;

class ClockAudio {
  src = "";
  currentTime = 0;
  playbackRate = 1;
  defaultPlaybackRate = 1;
  preservesPitch = true;
  paused = true;
  ended = false;
  error: MediaError | null = null;
  preload = "";
  private listeners = new Map<string, Set<() => void>>();

  play() {
    this.paused = false;
    this.ended = false;
    return Promise.resolve();
  }
  pause() {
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

const frame = () =>
  new Promise<void>((resolve) => {
    requestAnimationFrame(() => resolve());
  });

async function afterClockMoves() {
  await Promise.resolve();
  await frame();
  await frame();
}

beforeEach(() => {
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
      sound.setLines(lines, 0, false);
      sound.setRate(rate);
      sound.play();
      await afterClockMoves();
      const clock = audios[0];
      expect(clock).toBeDefined();

      let close = 0;
      for (const tone of tones) {
        clock!.currentTime = tone.at + 0.01;
        await afterClockMoves();
        const heard = sound.heard;
        const shown = lines[heard.index];
        const spoken = shown ? wordAt(shown, clock!.currentTime) : -1;
        const delay = Math.abs(clock!.currentTime - tone.at) * 1000;
        const sameWord =
          heard.index === tone.index &&
          heard.word === tone.word &&
          spoken === tone.word;
        if (sameWord && delay <= 150) close += 1;
      }
      expect(close / WORDS).toBeGreaterThanOrEqual(0.95);
      sound.close();
    },
    30_000,
  );
});
