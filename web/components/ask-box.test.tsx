import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  playlist,
  question,
  SilentSound,
  TestClock,
  type Fake,
} from "@/lib/samples";
import { Session } from "@/lib/session";
import type { Playlist, Question } from "@/lib/types";

import { AskBox } from "./ask-box";

let sound: SilentSound;
let session: Session;
let server: { playlist: Playlist; question: Question };

afterEach(cleanup);

beforeEach(() => {
  sound = new SilentSound();
  const clock = new TestClock();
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
  const api = Object.fromEntries(
    Object.entries(fake).map(([name, run]) => [name, vi.fn(run as never)]),
  ) as never;
  session = new Session(api, sound, server.playlist, "device", null, clock);
});

const show = () => {
  const view = render(<AskBox session={session} now={session.read()} />);
  const refresh = () =>
    view.rerender(<AskBox session={session} now={session.read()} />);
  session.subscribe(refresh);
  return view;
};

describe("question box [PLY-008] [PLY-009] [PLY-010] [M6.7]", () => {
  test("typing alone leaves playback running [PLY-008] [T-PLY-08]", async () => {
    const user = userEvent.setup();
    session.play();
    show();
    await user.type(screen.getByLabelText("Your question"), "Why?");
    expect(sound.playing).toBe(true);
    expect(session.read().notice).toBeNull();
    expect(session.read().capturing).toBe(false);
  });

  test("sending a typed question lets the sentence finish [PLY-008] [T-PLY-08]", async () => {
    const user = userEvent.setup();
    session.play();
    show();
    await user.type(screen.getByLabelText("Your question"), "Why?");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    expect(session.read().notice).toMatchObject({ kind: "next", text: "Why?" });
    expect(sound.playing).toBe(true);
    sound.finishLine();
    expect(sound.playing).toBe(false);
    expect(session.read().notice?.kind).toBe("checking");
  });

  test("the talk button pauses, and cancel resumes at the sentence start [PLY-009] [PLY-010] [T-PLY-08] [T-PLY-09]", async () => {
    const user = userEvent.setup();
    session.play();
    const line = session.read().timeline.lines[0]!;
    sound.go(0, (line.wordStarts[1] ?? line.start) + 0.01);
    show();
    await user.click(screen.getByRole("button", { name: "Talk" }));
    expect(sound.playing).toBe(false);
    expect(session.read().capturing).toBe(true);
    expect(screen.getByRole("button", { name: "Stop" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDefined();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(session.read().capturing).toBe(false);
    expect(sound.playing).toBe(true);
    expect(session.read().heard.word).toBe(0);
    expect(session.read().heard.time).toBe(line.start);
  });
});
