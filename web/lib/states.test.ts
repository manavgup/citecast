import { describe, expect, test, vi } from "vitest";

import type { Api } from "./api";
import { playlist, question, settle, SilentSound, TestClock } from "./samples";
import { Session, type Speech } from "./session";

// Every state of ES-01 section 4 that the session has, and everything that can happen in it.
// Loading and Error belong to the page. Waiting comes with M5.6.
const STATES = [
  "ready",
  "playing",
  "paused",
  "finishing",
  "asking",
  "capturing",
  "reply",
  "ended",
] as const;
type State = (typeof STATES)[number];

const setUp = () => {
  const server = { playlist: playlist(), question: question("q", "preparing") };
  const sound = new SilentSound();
  const clock = new TestClock();
  const speech: Speech = { play: vi.fn(), pause: vi.fn(), stop: vi.fn() };
  const api = {
    playlist: async () => server.playlist,
    question: async () => server.question,
    ask: async () => "q",
    cancel: async () => ({ state: "cancelled" }),
    saveProgress: async () => {},
    follow: () => () => {},
  } as unknown as Api;
  const session = new Session(api, sound, server.playlist, "d", null, clock);
  let endReply = () => {};
  session.say = (_, __, done) => ((endReply = done), speech);
  let begun = false;
  session.subscribe(() => (begun ||= session.read().playing));
  /** What the listener would call it. */
  const state = (): State => {
    const { notice, playing, ended } = session.read();
    // The notice of a second question covers the one for the first (rule 8).
    if (notice?.kind === "waiting") return playing ? "finishing" : "asking";
    if (notice?.kind === "checking") return "asking";
    if (session.read().capturing) return "capturing";
    if (ended) return "ended";
    if (notice?.kind === "not_covered" && playing && !sound.playing)
      return "reply";
    if (playing) return notice?.kind === "next" ? "finishing" : "playing";
    return begun ? "paused" : "ready";
  };
  const answer = async (kind: "inserted" | "not_covered") => {
    if (kind === "inserted")
      server.playlist = playlist([{ id: "q", after: ["a", 1] }], 2);
    server.question = question("q", kind);
    const reply = playlist().items[0]!;
    if (kind === "not_covered") server.question.say = [{ ...reply, text: "" }];
    await clock.pass(400);
  };
  return { session, sound, clock, state, answer, end: () => endReply() };
};
type Setup = ReturnType<typeof setUp>;

const REACH: Record<State, (s: Setup) => Promise<void> | void> = {
  ready: () => {},
  playing: ({ session }) => session.play(),
  paused: ({ session }) => {
    session.play();
    session.pause();
  },
  finishing: async ({ session }) => {
    session.play();
    void session.ask("Why?");
    await settle();
  },
  asking: async (s) => {
    await REACH.finishing(s);
    s.sound.finishLine();
  },
  capturing: ({ session }) => {
    session.play();
    session.talk();
  },
  reply: async (s) => {
    await REACH.asking(s);
    await s.answer("not_covered");
  },
  ended: ({ session, sound }) => {
    session.play();
    for (let n = 0; n < 8; n++) sound.finishLine();
  },
};

const EVENTS: Record<string, (s: Setup) => Promise<void> | void> = {
  play: ({ session }) => session.play(),
  pause: ({ session }) => session.pause(),
  seek: ({ session }) => session.seek(4),
  ask: ({ session }) => void session.ask("And why?"),
  talk: ({ session }) => session.talk(),
  cancel: ({ session }) => session.cancel(),
  "sentence ends": ({ sound }) => sound.finishLine(),
  "answer is ready": (s) => s.answer("inserted"),
  "not covered": (s) => s.answer("not_covered"),
  "8 seconds pass": ({ clock }) => clock.pass(8500),
  "reply ends": ({ end }) => end(),
};

// One column for each state, in the order above. "-" means that nothing may change.
const TABLE: Record<string, string> = {
  //                 ready      playing    paused     finishing  asking     capturing  reply      ended
  play: "            playing    -          playing    -          playing    -          -          playing",
  pause:
    "           -          paused     -          paused     paused     -          paused     -",
  seek: "            -          -          -          playing    playing    playing    playing    playing",
  ask: "             asking     finishing  asking     -          -          asking     -          asking",
  talk: "            capturing  capturing  capturing  -          -          paused     -          capturing",
  cancel:
    "          -          -          -          playing    playing    playing    playing    -",
  "sentence ends":
    " -          -          -          asking     -          -          -          -",
  "answer is ready":
    "-          -          -          playing    playing    -          -          -",
  "not covered":
    "   -          -          -          -          reply      -          -          -",
  "8 seconds pass":
    "-          -          -          -          playing    -          -          -",
  "reply ends":
    "    -          -          -          -          -          -          playing    -",
};

describe("player states [M5.3]", () => {
  for (const [event, row] of Object.entries(TABLE)) {
    const cells = row.trim().split(/\s+/);
    STATES.forEach((from, column) => {
      const to = cells[column] === "-" ? from : cells[column];
      test(`${from}: ${event} → ${to}`, async () => {
        const s = setUp();
        await REACH[from](s);
        expect(s.state()).toBe(from);
        const before = s.session.read().heard;
        await EVENTS[event]!(s);
        await settle();
        expect(s.state()).toBe(to);
        // What the screen says and what is heard must agree.
        const silent = to !== "playing" && to !== "finishing";
        expect(s.sound.playing).toBe(!silent);
        const moves = [
          "seek",
          "sentence ends",
          "play",
          "8 seconds pass",
          "answer is ready",
        ];
        if (
          !moves.includes(event) &&
          !(from === "capturing" && event === "cancel")
        )
          expect(s.session.read().heard).toEqual(before);
      });
    });
  }
});
