import { beforeEach, describe, expect, test, vi } from "vitest";

import type { Api } from "./api";
import { playlist, question, settle, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import { buildTimeline } from "./timeline";
import type { Playlist, Position, Question } from "./types";

// Questions in the middle of a segment, in the last line of a chapter, and a follow-up.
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
  const given = api as unknown as Api;
  session = new Session(given, sound, server.playlist, "d", place, clock);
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

describe("the original and the listener's copy [M5.7] [M6.13] [T-PLY-13]", () => {
  test("the original has only the script, joined as in the master", () => {
    session.hearOriginal(true);
    expect(now().timeline).toEqual(buildTimeline(playlist()));
    session.play();
    for (let n = 0; n < 8; n++) sound.finishLine();
    expect(sound.played.join(" ")).toBe(
      "a:s1 a:s2 a:s3 b:s1 b:s2 b:s3 c:s1 c:s2",
    );
  });

  // Every word of the copy: 16 in the script and 16 in answers.
  const lines = buildTimeline(playlist(COPY)).lines;
  const places = lines.flatMap((line, n) =>
    [0, 1].map((word) => {
      const script = lines.slice(n).find((l) => l.origin === "script");
      const stays = line.origin === "script";
      return {
        from: at(line.segment, line.sentence, word),
        to: stays ? `${line.key}:${word}` : `${script?.key}:0`,
      };
    }),
  );
  test("there are more than 20 places to try", () =>
    expect(places.length).toBeGreaterThan(20));

  for (const playing of [true, false])
    test.each(places)(
      `${playing ? "playing" : "paused"} at $from.segment_version_id $from.sentence_id $from.word → $to, there and back`,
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
        expect(now().timeline).toEqual(buildTimeline(server.playlist));
      },
    );

  test("a line of the script plays on without starting again", () => {
    start(COPY, at("b", "s2", 1));
    session.play();
    const go = vi.spyOn(sound, "go");
    session.hearOriginal(true);
    session.hearOriginal(false);
    expect(go).not.toHaveBeenCalled();
  });

  test("the saved copy does not change", async () => {
    const before = structuredClone(server.playlist);
    session.play();
    session.hearOriginal(true);
    session.hearOriginal(false);
    await settle();
    expect(now().playlist).toEqual(before);
    for (const call of [api.ask, api.cancel, api.retry])
      expect(call).not.toHaveBeenCalled();
  });

  test("asking returns to the copy, and the answer plays in its place", async () => {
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

describe("the original during a question [M6.13]", () => {
  test("from a late answer, it goes to where the listener was", () => {
    start(COPY, at("c", "s1", 1));
    session.play();
    session.playLate("q");
    session.hearOriginal(true);
    expect([here(), sound.playing]).toEqual(["c:s1:1", true]);
    sound.finishLine();
    sound.finishLine();
    expect(sound.played).toEqual(["c:s1", "c:s2"]);
  });

  test("also when that place is itself in an answer", () => {
    start(COPY, at("r-answer", "s1"));
    session.play();
    session.playLate("q");
    session.hearOriginal(true);
    expect([here(), sound.playing]).toEqual(["c:s1:0", true]);
  });

  test("while it looks for an answer, the original plays, and the answer is offered", async () => {
    start([]);
    session.play();
    void session.ask("New?");
    sound.finishLine();
    session.hearOriginal(true);
    expect([here(), sound.playing]).toEqual(["a:s2:0", true]);
    expect(now().notice?.kind).toBe("later");
    // Ahead of the listener, but the original does not have it.
    server = {
      playlist: playlist([{ id: "n", after: ["b", 1] }], 2),
      question: question("n", "inserted"),
    };
    await clock.pass(1000);
    expect(now()).toMatchObject({
      original: true,
      notice: { kind: "ready", question: "n" },
    });
    expect(now().timeline.added).toBe(0);
    // Another change of the copy does not take the offer away.
    await session.refresh();
    expect(now().notice?.kind).toBe("ready");
    session.playLate("n");
    expect(now().original).toBe(false);
    for (let n = 0; n < 3; n++) sound.finishLine();
    expect(sound.played).toEqual(["a:s1", "n-ack:s1", "n-answer:s1", "a:s2"]);
  });

  test("it ends what the hosts say outside the copy", async () => {
    const stop = vi.fn();
    session.say = () => ({ play: vi.fn(), pause: vi.fn(), stop });
    server.question = question("n", "not_covered", { text: "No." });
    server.question.say = [{ ...server.playlist.items[0]!, text: "No." }];
    session.play();
    void session.ask("New?");
    sound.finishLine();
    await clock.pass(400);
    session.hearOriginal(true);
    expect(stop).toHaveBeenCalledOnce();
    expect([here(), sound.playing]).toEqual(["a:s2:0", true]);
  });

  test("a removed answer sends a late answer's listener to the line after it", async () => {
    start(COPY, at("r-answer", "s1"));
    session.play();
    session.playLate("q");
    server.playlist = playlist([Q, F], 2);
    await session.refresh();
    for (let n = 0; n < 5; n++) sound.finishLine();
    // Without the removed answer, the place to go back to is the next line of the script.
    expect(sound.played).toContain("c:s1");
    expect(sound.played).not.toContain("a:s2");
  });
});
