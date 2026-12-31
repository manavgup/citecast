import { describe, expect, test, vi } from "vitest";

import type { Api } from "./api";
import { playlist, settle, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import { buildTimeline } from "./timeline";

/** The same numbers every time, so a failure can be repeated. */
function numbers(seed: number) {
  let state = seed + 1;
  return (below: number) => {
    state = (state * 48271) % 2147483647;
    return state % below;
  };
}

type Asked = { id: string; after: [string, number]; parent?: string };
const LENGTHS: Record<string, number> = { a: 3, b: 3, c: 2 };

/** Adds or removes a question at random. Removing one takes its follow-ups too. */
function change(asked: Asked[], pick: (below: number) => number, id: string) {
  const roots = asked.filter((one) => !one.parent);
  const gone = asked[pick(asked.length || 1)];
  if (gone && pick(3) === 0)
    return asked.filter((one) => one !== gone && one.parent !== gone.id);
  const parent = roots[pick(roots.length || 1)];
  if (parent && pick(3) === 0)
    return [...asked, { ...parent, id, parent: parent.id }];
  const segment = "abc"[pick(3)] as string;
  const place = pick((LENGTHS[segment] ?? 0) + 1);
  return [...asked, { id, after: [segment, place] as [string, number] }];
}

describe("after random changes", () => {
  test("the original and added lengths are the sums in ES-01 3.5 [T-PLY-04] [M5.1]", () => {
    for (let seed = 0; seed < 200; seed++) {
      const pick = numbers(seed);
      let asked: Asked[] = [];
      for (let step = 0; step < 10; step++) {
        asked = change(asked, pick, `q${step}`);
        const now = buildTimeline(playlist(asked));
        // Eight sentences of 1 s, and 0.12 s between two speakers in a chapter's file.
        expect(now.original).toBeCloseTo(8.12);
        // An answer has three lines of 1 s, and a follow-up has two.
        const added = asked.reduce((sum, q) => sum + (q.parent ? 2 : 3), 0);
        expect(now.added).toBeCloseTo(added);
        expect(now.total).toBeCloseTo(now.original + now.added);
        const ends = now.lines.map((line) => line.at + line.end - line.start);
        now.lines.slice(1).forEach((line, n) => {
          expect(line.at).toBeCloseTo(ends[n] ?? -1);
        });
      }
    }
  });

  test("a player that loses events ends with the same playlist as a fresh load [T-BRN-10] [M5.2]", async () => {
    for (let seed = 0; seed < 50; seed++) {
      const pick = numbers(seed);
      let hear: (version: number) => void = () => {};
      let server = playlist();
      const load = vi.fn(async () => server);
      const api = {
        playlist: load,
        follow: (_: string, __: number, onChange: typeof hear) => {
          hear = onChange;
          return () => {};
        },
        saveProgress: async () => {},
      } as unknown as Api;
      const sound = new SilentSound();
      const session = new Session(
        api,
        sound,
        server,
        "d",
        null,
        new TestClock(),
      );
      session.play();
      let asked: Asked[] = [];
      for (let step = 0; step < 8; step++) {
        asked = change(asked, pick, `q${step}`);
        server = playlist(asked, server.version + 1);
        if (pick(2)) hear(server.version);
        await settle();
        if (pick(2)) sound.finishLine();
      }
      // What a player is sent when it connects again.
      hear(server.version);
      await settle();
      const now = session.read();
      expect(now.playlist).toEqual(server);
      expect(now.timeline).toEqual(buildTimeline(server));
      // An event it already has is not loaded twice.
      const loads = load.mock.calls.length;
      hear(server.version);
      hear(server.version - 1);
      await settle();
      expect(load).toHaveBeenCalledTimes(loads);
      session.close();
    }
  });
});
