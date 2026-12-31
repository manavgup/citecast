import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { beforeEach, describe, expect, test, vi } from "vitest";

import {
  playlist,
  question,
  settle,
  SilentSound,
  TestClock,
  type Fake,
} from "./samples";
import { Session } from "./session";
import type { Playlist, Question } from "./types";

let sound: SilentSound;
let clock: TestClock;
let server: { playlist: Playlist; question: Question };
let api: { [K in keyof Fake]: ReturnType<typeof vi.fn> & Fake[K] };
let session: Session;

const kind = () => session.read().notice?.kind;
const heard = () => {
  const { timeline, heard } = session.read();
  return timeline.lines[heard.index];
};
const mine = { id: "q", after: ["a", 2] as [string, number] };
const spokenMine = { id: "q", after: ["a", 1] as [string, number] };

const answer = (...asked: Parameters<typeof playlist>[0] & object) => {
  server.playlist = playlist(asked, server.playlist.version + 1);
  server.question = question(asked.at(-1)?.id ?? "", "inserted");
};

/** Places the listener in a:s2 at the start, middle or end of that sentence. */
const place = (where: "start" | "middle" | "end") => {
  const lines = session.read().timeline.lines;
  const index = lines.findIndex((line) => line.key === "a:s2");
  const line = lines[index]!;
  const time =
    where === "start"
      ? line.start
      : where === "middle"
        ? (line.wordStarts[1] ?? line.start)
        : line.end - 0.05;
  sound.go(index, time);
};

beforeEach(() => {
  sound = new SilentSound();
  clock = new TestClock();
  server = { playlist: playlist(), question: question("q", "preparing") };
  const fake: Fake = {
    signIn: async () => {},
    signOut: async () => {},
    me: async () => ({ name: "ana" }),
    episodes: async () => [],
    open: async () => "branch",
    playlist: async () => server.playlist,
    ask: async () => server.question.question_id,
    question: async () => server.question,
    cancel: async () => ({ state: "cancelled" }),
    retry: async () => ({}),
    remove: async () => ({}),
    follow: () => () => {},
    progress: async () => null,
    saveProgress: async () => {},
  };
  api = Object.fromEntries(
    Object.entries(fake).map(([name, run]) => [name, vi.fn(run as never)]),
  ) as never;
  session = new Session(api, sound, server.playlist, "device", null, clock);
});

describe("typed and spoken questions [T-PLY-08] [PLY-008] [PLY-010] [M6.7]", () => {
  test.each(["start", "middle", "end"] as const)(
    "a typed question at the %s of a sentence finishes that sentence, then pauses",
    async (where) => {
      session.play();
      place(where);
      void session.ask("What?");
      expect(kind()).toBe("next");
      expect(sound.playing).toBe(true);
      expect(api.ask.mock.calls[0]?.[1]).toMatchObject({
        text: "What?",
        input: "text",
        anchor: { segment_version_id: "a", sentence_id: "s2" },
      });
      sound.finishLine();
      expect(sound.played).toEqual(["a:s2"]);
      expect([kind(), sound.playing, heard()?.key]).toEqual([
        "checking",
        false,
        "a:s3",
      ]);
    },
  );

  test.each(["start", "middle", "end"] as const)(
    "cancelling a typed question at the %s of a sentence resumes the next sentence",
    async (where) => {
      session.play();
      place(where);
      void session.ask("What?");
      sound.finishLine();
      await settle();
      await session.cancel();
      expect([kind(), sound.playing, heard()?.key]).toEqual([
        "cancelled",
        true,
        "a:s3",
      ]);
    },
  );

  test.each(["start", "middle", "end"] as const)(
    "pressing talk at the %s of a sentence pauses at once, and cancel resumes at its start",
    async (where) => {
      session.play();
      place(where);
      session.talk();
      expect(session.read().capturing).toBe(true);
      expect(sound.playing).toBe(false);
      expect(heard()?.key).toBe("a:s2");
      expect(sound.played).toEqual([]);
      await session.cancel();
      expect(session.read().capturing).toBe(false);
      expect(sound.playing).toBe(true);
      expect(heard()?.key).toBe("a:s2");
      expect(heard() && session.read().heard.word).toBe(0);
      expect(session.read().heard.time).toBe(heard()?.start);
    },
  );

  test.each(["start", "middle", "end"] as const)(
    "a spoken question at the %s of a sentence is sent as voice, from that sentence",
    async (where) => {
      session.play();
      place(where);
      session.talk();
      void session.ask("What?");
      await settle();
      expect(session.read().capturing).toBe(false);
      expect(kind()).toBe("checking");
      expect(api.ask.mock.calls[0]?.[1]).toMatchObject({
        text: "What?",
        input: "voice",
        anchor: { segment_version_id: "a", sentence_id: "s2" },
      });
      answer(spokenMine);
      await clock.pass(400);
      expect(sound.playing).toBe(true);
      sound.finishLine();
      sound.finishLine();
      sound.finishLine();
      expect(sound.played.slice(0, 3)).toEqual([
        "q-ack:s1",
        "q-answer:s1",
        "q-bridge:s1",
      ]);
      expect(heard()?.key).toBe("a:s2");
      expect(session.read().heard.word).toBe(0);
    },
  );

  test("cancelling a spoken question after it was sent resumes at the start of the interrupted sentence", async () => {
    session.play();
    place("middle");
    session.talk();
    void session.ask("What?");
    await settle();
    await session.cancel();
    expect(sound.playing).toBe(true);
    expect(heard()?.key).toBe("a:s2");
    expect(session.read().heard.word).toBe(0);
    expect(session.read().heard.time).toBe(heard()?.start);
  });

  test("a typed answer still follows the finished sentence", async () => {
    session.play();
    place("middle");
    void session.ask("What?");
    sound.finishLine();
    answer(mine);
    await clock.pass(400);
    expect(sound.playing).toBe(true);
    sound.finishLine();
    expect(sound.played).toEqual(["a:s2", "q-ack:s1"]);
  });
});

describe("talk pauses quickly [T-PLY-09] [PLY-009] [M6.7]", () => {
  test("pressing talk pauses within 200 ms in 95 of 100 tries", async () => {
    const times: number[] = [];
    for (let n = 0; n < 100; n++) {
      session.play();
      place(n % 3 === 0 ? "start" : n % 3 === 1 ? "middle" : "end");
      const began = performance.now();
      session.talk();
      times.push(performance.now() - began);
      expect(sound.playing).toBe(false);
      await session.cancel();
    }
    times.sort((a, b) => a - b);
    const slow = times.filter((ms) => ms > 200).length;
    expect(slow).toBeLessThanOrEqual(5);
    expect(times[94]).toBeLessThanOrEqual(200);
  });
});

describe("play controls and the question box stay in reach [PLY-014] [M6.7]", () => {
  test("the player deck sticks to the top and the question box to the bottom", () => {
    const css = readFileSync(
      resolve(import.meta.dirname, "../app/globals.css"),
      "utf8",
    );
    expect(css).toMatch(/\.deck\s*\{[^}]*position:\s*sticky/s);
    expect(css).toMatch(/\.deck\s*\{[^}]*top:\s*0/s);
    expect(css).toMatch(/\.ask\s*\{[^}]*position:\s*sticky/s);
    expect(css).toMatch(/\.ask\s*\{[^}]*bottom:\s*0/s);
  });
});
