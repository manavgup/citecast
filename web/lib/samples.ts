// Small playlists for tests, and stand-ins for the API and the sound.
import type { Api } from "./api";
import type { Clock } from "./session";
import type { Heard, Sound } from "./sound";
import { runsOn, wordAt, type Line } from "./timeline";
import type { Item, Origin, Playlist, Question, QuestionState } from "./types";

/** Each word lasts 0.5 s. Sentences have two words. */
const WORD = 500;

function item(
  segment: string,
  range: [number, number],
  count: number,
  more: Partial<Item> = {},
): Item {
  return {
    id: `${segment}:${range[0]}`,
    segment_version_id: segment,
    speaker_id: "host_a",
    origin: "script",
    chapter: 1,
    sentences: range,
    question_id: null,
    reviewed: true,
    render: {
      id: segment,
      url: `/files/${segment}?signature=1`,
      voice: "warm",
      duration_ms: count * 2 * WORD,
      sentences: Array.from({ length: count }, (_, n) => ({
        id: `s${n + 1}`,
        start_ms: n * 2 * WORD,
        words: [
          [n * 2 * WORD, n * 2 * WORD + WORD],
          [n * 2 * WORD + WORD, (n + 1) * 2 * WORD],
        ],
      })),
    },
    ...more,
  };
}

type Asked = {
  id: string;
  after: [string, number];
  parent?: string;
  state?: QuestionState;
};

/** Segments a and b of 3 sentences in chapter 1, and c of 2 in chapter 2. */
export function playlist(asked: Asked[] = [], version = 1): Playlist {
  const counts: Record<string, number> = { a: 3, b: 3, c: 2 };
  const items: Item[] = [];
  const answer = (one: Asked): Item[] => {
    const line = (origin: Origin, name: string) =>
      item(`${one.id}-${name}`, [0, 1], 1, { origin, question_id: one.id });
    return [
      line("acknowledgement", "ack"),
      line("answer", "answer"),
      ...asked.filter((q) => q.parent === one.id).flatMap(answer),
      ...(one.parent ? [] : [line("bridge", "bridge")]),
    ];
  };
  for (const [name, count] of Object.entries(counts)) {
    const chapter = name === "c" ? 2 : 1;
    let from = 0;
    const cuts = asked
      .filter((q) => !q.parent && q.after[0] === name)
      .toSorted((a, b) => a.after[1] - b.after[1]);
    for (const one of cuts) {
      if (one.after[1] > from)
        items.push(item(name, [from, one.after[1]], count, { chapter }));
      items.push(...answer(one).map((i) => ({ ...i, chapter })));
      from = one.after[1];
    }
    if (from < count) items.push(item(name, [from, count], count, { chapter }));
  }
  const segments: Playlist["segments"] = {};
  for (const one of items)
    segments[one.segment_version_id] = (one.render?.sentences ?? []).map(
      ({ id }) => ({
        id,
        words: [`${one.segment_version_id}.${id}.1`, "2"],
        citations: [],
      }),
    );
  return {
    branch_id: "branch",
    version,
    newer_version_id: null,
    title: "Sample",
    about: "",
    chapters: [
      {
        number: 1,
        title: "One",
        // 120 ms between two speakers.
        audio: { url: "/files/one?signature=1", starts: { b: 3120, a: 0 } },
      },
      { number: 2, title: "Two", audio: null },
    ],
    voices: {},
    items,
    segments,
    passages: {},
    suggestions: [],
    questions: asked.map((one) => question(one.id, one.state ?? "inserted")),
  };
}

export function question(
  id: string,
  state: QuestionState,
  result: Question["result"] = {},
): Question {
  return {
    question_id: id,
    state,
    text: `Question ${id}?`,
    parent_question_id: null,
    anchor: { segment_version_id: "a", sentence_id: "s1", word: 0 },
    result,
    say: [],
  };
}

/** Plays with no sound, as fast as a test's clock runs. */
export class SilentSound implements Sound {
  onMove: Sound["onMove"] = () => {};
  onHeld: Sound["onHeld"] = () => {};
  onEnd: Sound["onEnd"] = () => {};
  onTrouble: Sound["onTrouble"] = () => {};
  onWait: Sound["onWait"] = () => {};
  playing = false;
  /** The next part is not ready. Playback waits until this is cleared. */
  slow = false;
  rate = 1;
  heard: Heard = { index: 0, word: 0, time: 0 };
  /** Every sentence that was heard to its end. */
  played: string[] = [];
  private lines: Line[] = [];
  private stop: number | null = null;

  setLines(lines: Line[], index: number, same: boolean) {
    this.lines = lines;
    this.stop = null;
    if (same) {
      this.heard = { ...this.heard, index };
      this.onMove(this.heard);
    } else this.go(index, lines[index]?.start ?? 0);
  }
  play() {
    if (this.slow) {
      this.playing = false;
      this.onWait(true);
      return;
    }
    this.playing = true;
    this.onWait(false);
  }
  pause() {
    this.playing = false;
    this.onWait(false);
  }
  /** Holds playback, as a slow network or a part that is still being made. */
  setSlow(slow: boolean) {
    this.slow = slow;
    if (slow) {
      const wasPlaying = this.playing;
      this.playing = false;
      if (wasPlaying) this.onWait(true);
    } else this.onWait(false);
  }
  go(index: number, time: number) {
    this.stop = null;
    const line = this.lines[index];
    this.heard = { index, time, word: line ? wordAt(line, time) : 0 };
    this.onMove(this.heard);
  }
  stopAfter(index: number | null) {
    this.stop = index;
  }
  setRate(rate: number) {
    this.rate = rate;
  }
  close() {}

  /** Finishes the sentence that is playing. */
  finishLine() {
    if (!this.playing) return;
    const { index } = this.heard;
    this.played.push(this.lines[index]?.key ?? "");
    const next = this.lines[index + 1];
    const held = index === this.stop;
    if (held || !next) this.playing = false;
    if (next) {
      const stop = this.stop;
      this.go(index + 1, next.start);
      this.stop = held ? null : stop;
    }
    if (held) this.onHeld();
    else if (!next) this.onEnd();
  }
  joined(a: number) {
    return runsOn(this.lines[a], this.lines[a + 1]);
  }
}

/** Time moves only when a test says so. */
export class TestClock implements Clock {
  private now = 0;
  private waiting: { at: number; run: () => void }[] = [];
  private ids = 0;
  newId = () => `request-${++this.ids}`;
  after = (ms: number, run: () => void) => {
    const one = { at: this.now + ms, run };
    this.waiting.push(one);
    return () => {
      this.waiting = this.waiting.filter((other) => other !== one);
    };
  };
  async pass(ms: number) {
    const until = this.now + ms;
    for (;;) {
      await settle();
      const next = this.waiting
        .filter((one) => one.at <= until)
        .sort((a, b) => a.at - b.at)[0];
      if (!next) break;
      this.waiting = this.waiting.filter((one) => one !== next);
      this.now = next.at;
      next.run();
    }
    this.now = until;
  }
}

export const settle = async () => {
  for (let n = 0; n < 20; n++) await Promise.resolve();
};

export type Fake = { [K in keyof Api]: Api[K] };
