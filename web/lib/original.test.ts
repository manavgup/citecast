import { beforeEach, describe, expect, test, vi } from "vitest";

import type { Api } from "./api";
import { playlist, question, settle, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import { buildTimeline } from "./timeline";
import type { Playlist, Position, Question } from "./types";

// Questions in the middle of a segment, at the end of a chapter, and a follow-up.
const Q = { id: "q", after: ["a", 1] as [string, number] };
const F = { ...Q, id: "f", parent: "q" };
const R = { id: "r", after: ["b", 3] as [string, number] };
const COPY = [Q, F, R];

let sound: SilentSound;
let clock: TestClock;
let session: Session;
let server: { playlist: Playlist; question: Question };
const api = {
  playlist: vi.fn(async () => server.playlist),
  question: vi.fn(async () => server.question),
  ask: vi.fn(async () => "n"),
  cancel: vi.fn(async () => ({ state: "cancelled" })),
  retry: vi.fn(async () => ({})),
  saveProgress: vi.fn(async () => {}),
  follow: () => () => {},
};

const start = (asked = COPY, place: Position | null = null) => {
  server = { playlist: playlist(asked), question: question("n", "preparing") };
  sound = new SilentSound();
  clock = new TestClock();
  session = new Session(
    api as unknown as Api,
    sound,
    server.playlist,
    "d",
    place,
    clock,
  );
};
const now = () => session.read();
const here = () => {
  const { timeline, heard } = now();
  return `${timeline.lines[heard.index]?.key}:${heard.word}`;
};
const at = (segment: string, sentence: string, word = 0) => ({
  segment_version_id: segment,
  sentence_id: sentence,
  word,
});

beforeEach(() => {
  vi.clearAllMocks();
  start();
});

describe("the original and the listener's copy [M5.7] [T-PLY-13] [PLY-016]", () => {
  test("the original has only the script, joined as in the master [T-PLY-13]", () => {
    session.hearOriginal(true);
    expect(now().timeline.lines.map((line) => line.key)).toEqual(
      buildTimeline(playlist()).lines.map((line) => line.key),
    );
    expect(now().timeline.lines.every((line) => line.origin === "script")).toBe(
      true,
    );
    // Split script lines join again, and chapter 1 still plays as one file.
    expect(now().timeline.lines[1]?.file).toBe("/files/one");
    expect(now().timeline.added).toBe(0);
    session.play();
    for (let n = 0; n < 8; n++) sound.finishLine();
    expect(sound.played.join(" ")).toBe(
      "a:s1 a:s2 a:s3 b:s1 b:s2 b:s3 c:s1 c:s2",
    );
  });

  const lines = buildTimeline(playlist(COPY)).lines;
  const places = lines.flatMap((line, n) =>
    [0, 1].map((word) => {
      const script = lines.slice(n).find((one) => one.origin === "script");
      const stays = line.origin === "script";
      return {
        from: at(line.segment, line.sentence, word),
        to: stays ? `${line.key}:${word}` : `${script?.key}:0`,
        inside: line.origin !== "script",
      };
    }),
  );

  test("there are more than 20 places to try, including inside an answer [T-PLY-13]", () => {
    expect(places.length).toBeGreaterThan(20);
    expect(places.some((place) => place.inside)).toBe(true);
  });

  for (const playing of [true, false])
    test.each(places)(
      `${playing ? "playing" : "paused"} at $from.segment_version_id $from.sentence_id $from.word → $to, there and back [T-PLY-13]`,
      ({ from, to }) => {
        start(COPY, from);
        if (playing) session.play();
        session.hearOriginal(true);
        expect([here(), sound.playing, now().playing]).toEqual([
          to,
          playing,
          playing,
        ]);
        session.hearOriginal(false);
        expect([here(), sound.playing]).toEqual([to, playing]);
        expect(now().timeline.lines.map((line) => line.key)).toEqual(
          buildTimeline(server.playlist).lines.map((line) => line.key),
        );
      },
    );

  test("a line of the script plays on without starting again [T-PLY-13]", () => {
    start(COPY, at("b", "s2", 1));
    session.play();
    const go = vi.spyOn(sound, "go");
    session.hearOriginal(true);
    session.hearOriginal(false);
    expect(go).not.toHaveBeenCalled();
  });

  test("the saved copy does not change [PLY-016]", async () => {
    const before = structuredClone(server.playlist);
    session.play();
    session.hearOriginal(true);
    session.hearOriginal(false);
    await settle();
    expect(now().playlist).toEqual(before);
    for (const call of [api.ask, api.cancel, api.retry])
      expect(call).not.toHaveBeenCalled();
  });

  test("asking returns to the copy, and the answer plays in its place [PLY-016]", async () => {
    start(COPY, at("b", "s1", 1));
    session.hearOriginal(true);
    session.play();
    void session.ask("New?");
    expect(now().original).toBe(false);
    expect(here()).toBe("b:s1:1");
    expect(api.ask.mock.calls[0]).toMatchObject([
      "branch",
      { anchor: at("b", "s1", 1) },
    ]);
    sound.finishLine();
    const asked = [...COPY, { id: "n", after: ["b", 1] as [string, number] }];
    server = {
      playlist: playlist(asked, 2),
      question: question("n", "inserted"),
    };
    await clock.pass(400);
    sound.finishLine();
    expect(sound.played).toEqual(["b:s1", "n-ack:s1"]);
  });
});
