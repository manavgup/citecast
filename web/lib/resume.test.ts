import { beforeEach, describe, expect, test, vi } from "vitest";

import type { Api } from "./api";
import { playlist, settle, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import { buildTimeline, findPosition, positionOf } from "./timeline";
import type { Item, Origin, Playlist, Position } from "./types";

/** The same numbers every time, so a failure can be repeated. */
function numbers(seed: number) {
  let state = seed + 1;
  return (below: number) => {
    state = (state * 48271) % 2147483647;
    return state % below;
  };
}

const WORD = 500;

function line(
  segment: string,
  sentences: number,
  more: Partial<Item> = {},
): Item {
  return {
    id: `${segment}:0`,
    segment_version_id: segment,
    speaker_id: "host_a",
    origin: "script",
    chapter: 1,
    sentences: [0, sentences],
    question_id: null,
    reviewed: true,
    render: {
      id: segment,
      url: `/files/${segment}?signature=1`,
      voice: "warm",
      duration_ms: sentences * 2 * WORD,
      sentences: Array.from({ length: sentences }, (_, n) => ({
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

/** Twenty-four seconds of script, with an insert after the eighth sentence. */
function longPlaylist(insert: boolean): Playlist {
  const script = line("long", 24);
  const items: Item[] = [];
  if (!insert) items.push(script);
  else {
    items.push({ ...script, id: "long:0", sentences: [0, 8] });
    const answer = (origin: Origin, name: string) =>
      line(`q-${name}`, 1, {
        origin,
        question_id: "q",
        chapter: 1,
      });
    items.push(
      answer("acknowledgement", "ack"),
      answer("answer", "answer"),
      answer("bridge", "bridge"),
      { ...script, id: "long:8", sentences: [8, 24] },
    );
  }
  const base = playlist();
  const segments: Playlist["segments"] = {};
  for (const one of items)
    segments[one.segment_version_id] = (one.render?.sentences ?? []).map(
      ({ id }) => ({
        id,
        words: [`${one.segment_version_id}.${id}.1`, "2"],
        citations: [],
      }),
    );
  return { ...base, items, segments, chapters: base.chapters.slice(0, 1) };
}

function timeOf(copy: Playlist, position: Position): number {
  const timeline = buildTimeline(copy);
  const place = findPosition(timeline.lines, position);
  if (!place) return 0;
  const found = timeline.lines[place.index];
  if (!found) return 0;
  return found.at + (place.time - found.start);
}

type Saved = { position: Position; percent: number; device_id: string };

let sound: SilentSound;
let clock: TestClock;
let copy: Playlist;
let saved: Saved | null;
let api: Api;

beforeEach(() => {
  sound = new SilentSound();
  clock = new TestClock();
  copy = longPlaylist(false);
  saved = null;
  api = {
    playlist: async () => copy,
    follow: () => () => {},
    saveProgress: async (_branch: string, body: Saved) => {
      saved = body;
    },
  } as unknown as Api;
});

const open = (start: Position | null, other: Position | null = null) =>
  new Session(api, sound, copy, "device", start, clock, other);

describe("refresh, crash and other device [T-PLY-06] [PLY-006] [M6.15]", () => {
  test("after a refresh the player offers to resume at the saved word", () => {
    const place = { segment_version_id: "long", sentence_id: "s10", word: 1 };
    const session = open(place);
    expect(session.read().offer).toEqual({ kind: "resume" });
    expect(session.read().playing).toBe(false);
    const { timeline, heard } = session.read();
    expect(timeline.lines[heard.index]?.sentence).toBe("s10");
    expect(heard.word).toBe(1);
    session.resume();
    expect(session.read().offer).toBeNull();
    expect(session.read().playing).toBe(true);
  });

  test("another device that saved later is offered, and the place does not jump", () => {
    const mine = { segment_version_id: "long", sentence_id: "s4", word: 0 };
    const theirs = { segment_version_id: "long", sentence_id: "s18", word: 0 };
    const session = open(mine, theirs);
    expect(session.read().offer).toEqual({
      kind: "other_device",
      position: theirs,
    });
    const { timeline, heard } = session.read();
    expect(timeline.lines[heard.index]?.sentence).toBe("s4");
    session.continueOther();
    expect(session.read().offer).toBeNull();
    expect(
      session.read().timeline.lines[session.read().heard.index]?.sentence,
    ).toBe("s18");
  });

  test("staying here keeps this device's place", () => {
    const mine = { segment_version_id: "long", sentence_id: "s4", word: 0 };
    const theirs = { segment_version_id: "long", sentence_id: "s18", word: 0 };
    const session = open(mine, theirs);
    session.stayHere();
    expect(session.read().offer).toBeNull();
    expect(
      session.read().timeline.lines[session.read().heard.index]?.sentence,
    ).toBe("s4");
    expect(session.read().playing).toBe(false);
  });

  test("asking a question saves the place", async () => {
    copy = playlist();
    const save = vi.fn(async (_branch: string, body: Saved) => {
      saved = body;
    });
    api.saveProgress = save;
    const session = new Session(api, sound, copy, "device", null, clock);
    session.play();
    void session.ask("What?");
    await settle();
    expect(save).toHaveBeenCalled();
  });

  test("refresh and force-close at 20 random moments, including during an insert", async () => {
    const pick = numbers(67);
    for (let moment = 0; moment < 20; moment++) {
      const insert = moment >= 10;
      copy = longPlaylist(insert);
      saved = null;
      sound = new SilentSound();
      clock = new TestClock();
      const session = open(null);
      session.play();
      const lines = 4 + pick(insert ? 14 : 16);
      for (let n = 0; n < lines; n++) {
        sound.finishLine();
        await clock.pass(1000);
      }
      const heardNow = session.read().heard;
      const lineNow = session.read().timeline.lines[heardNow.index];
      const crashAt = session.time();
      const refresh = pick(2) === 0;
      if (refresh) session.close();
      // Force-close keeps only the last save that already went out.
      const last = saved as Saved | null;
      const kept = last?.position ?? null;
      if (kept) {
        const behind = crashAt - timeOf(copy, kept);
        expect(behind).toBeGreaterThanOrEqual(-0.05);
        expect(behind).toBeLessThanOrEqual(10);
      } else {
        expect(crashAt).toBeLessThanOrEqual(10);
      }
      sound = new SilentSound();
      clock = new TestClock();
      const again = open(kept);
      if (kept) {
        expect(again.read().offer).toEqual({ kind: "resume" });
        const back = again.time();
        expect(crashAt - back).toBeLessThanOrEqual(10);
        expect(back).toBeLessThanOrEqual(crashAt + 0.05);
        if (insert && lineNow?.question === "q") {
          const now = again.read();
          expect(now.timeline.lines[now.heard.index]?.question).toBe("q");
        }
      } else {
        expect(again.read().offer).toBeNull();
      }
      again.close();
    }
  });

  test("a refresh during an insert returns to the same insert word", () => {
    copy = longPlaylist(true);
    const session = open(null);
    session.play();
    // Eight script sentences, then the acknowledgement of the insert.
    for (let n = 0; n < 9; n++) sound.finishLine();
    const { timeline, heard } = session.read();
    const here = timeline.lines[heard.index];
    expect(here?.question).toBe("q");
    session.close();
    const last = saved as Saved | null;
    expect(last?.position).toEqual(positionOf(here!, heard.word));
    const again = open(last!.position);
    const now = again.read();
    expect(now.timeline.lines[now.heard.index]?.key).toBe(here?.key);
    expect(now.offer).toEqual({ kind: "resume" });
  });
});
