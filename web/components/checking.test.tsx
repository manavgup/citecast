import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  playlist,
  question,
  settle,
  SilentSound,
  TestClock,
  type Fake,
} from "@/lib/samples";
import { Session } from "@/lib/session";
import type { Playlist, Question } from "@/lib/types";

import { AskBox } from "./ask-box";
import { Transcript } from "./transcript";
import { Transport } from "./transport";

let sound: SilentSound;
let clock: TestClock;
let session: Session;
let server: { playlist: Playlist; question: Question };
let api: { [K in keyof Fake]: ReturnType<typeof vi.fn> & Fake[K] };

afterEach(cleanup);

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

const show = () => {
  const view = render(
    <>
      <Transport session={session} now={session.read()} />
      <Transcript
        session={session}
        now={session.read()}
        following={false}
        onScrollAway={() => {}}
        onCite={() => {}}
      />
      <AskBox session={session} now={session.read()} />
    </>,
  );
  const refresh = () =>
    view.rerender(
      <>
        <Transport session={session} now={session.read()} />
        <Transcript
          session={session}
          now={session.read()}
          following={false}
          onScrollAway={() => {}}
          onCite={() => {}}
        />
        <AskBox session={session} now={session.read()} />
      </>,
    );
  session.subscribe(refresh);
  return view;
};

const asked = (text: string) => {
  const next = playlist([{ id: "q", after: ["a", 1] }], 2);
  next.questions = [{ ...question("q", "inserted"), text }];
  server.playlist = next;
  server.question = { ...question("q", "inserted"), text };
};

describe("checking, cancelled and answered [M6.8]", () => {
  test("checking shows the question, and cancel resumes the script [PLY-010]", async () => {
    const user = userEvent.setup();
    session.play();
    show();
    await user.type(
      screen.getByLabelText("Your question"),
      "What is a standard change?",
    );
    await user.click(screen.getByRole("button", { name: "Ask" }));
    sound.finishLine();
    expect(session.read().notice).toMatchObject({
      kind: "checking",
      text: "What is a standard change?",
    });
    expect(screen.getByText("Looking for the answer")).toBeDefined();
    expect(screen.getByText("What is a standard change?")).toBeDefined();
    await user.click(screen.getByRole("button", { name: "Cancel and resume" }));
    await settle();
    expect(sound.playing).toBe(true);
    expect(screen.getByText("Question cancelled")).toBeDefined();
    expect(screen.getByText("The question was cancelled.")).toBeDefined();
  });

  test("cancel after a spoken question resumes at the interrupted sentence [PLY-010]", async () => {
    const user = userEvent.setup();
    session.play();
    const line = session.read().timeline.lines[1]!;
    sound.go(1, (line.wordStarts[1] ?? line.start) + 0.01);
    show();
    await user.click(screen.getByRole("button", { name: "Talk" }));
    await user.click(screen.getByRole("button", { name: "Stop" }));
    await user.type(screen.getByLabelText("Your question"), "Spoken?");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    await settle();
    expect(session.read().notice?.kind).toBe("checking");
    await user.click(screen.getByRole("button", { name: "Cancel and resume" }));
    await settle();
    expect(sound.playing).toBe(true);
    expect(session.read().heard.word).toBe(0);
    expect(session.read().timeline.lines[session.read().heard.index]?.key).toBe(
      line.key,
    );
  });

  test("play and seek still work while an answer is being prepared [PLY-011]", async () => {
    const user = userEvent.setup();
    session.play();
    show();
    await user.type(screen.getByLabelText("Your question"), "Why?");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    sound.finishLine();
    expect(session.read().notice?.kind).toBe("checking");
    expect(sound.playing).toBe(false);
    await user.click(screen.getByRole("button", { name: "Play" }));
    expect(sound.playing).toBe(true);
    expect(session.read().notice?.kind).toBe("later");
    const before = session.time();
    session.seek(4);
    expect(session.time()).not.toBe(before);
    expect(sound.playing).toBe(true);
  });

  test("an inserted answer shows Example answer on screen and to a screen reader [T-PLY-14] [PLY-017]", () => {
    asked("What is a standard change?");
    session = new Session(api, sound, server.playlist, "device", null, clock);
    show();
    const answer = screen.getByRole("region", {
      name: /Example answer.*What is a standard change/,
    });
    expect(answer).toBeDefined();
    expect(screen.getByText("Example answer")).toBeDefined();
    expect(screen.getByText("What is a standard change?")).toBeDefined();
  });

  test("the screen keeps the original question text [T-PLY-20] [PLY-022]", () => {
    const original = "What counts as a standrd change, Priya?";
    asked(original);
    session = new Session(api, sound, server.playlist, "device", null, clock);
    show();
    expect(screen.getByRole("heading", { name: original })).toBeDefined();
  });
});
