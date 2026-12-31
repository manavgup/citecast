import { cleanup, render, screen, waitFor } from "@testing-library/react";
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
import { PATIENCE_MS, Session } from "@/lib/session";
import type { Playlist, Question } from "@/lib/types";

import { AskBox } from "./ask-box";
import { Transport } from "./transport";

let sound: SilentSound;
let clock: TestClock;
let session: Session;
let server: { playlist: Playlist; question: Question };
let api: { [K in keyof Fake]: ReturnType<typeof vi.fn> & Fake[K] };

const mine = { id: "q", after: ["a", 1] as [string, number] };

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
  session.say = (_files, _rate, done) => {
    queueMicrotask(done);
    return { play: () => {}, pause: () => {}, stop: () => {} };
  };
});

const show = () => {
  const view = render(
    <>
      <Transport session={session} now={session.read()} />
      <AskBox session={session} now={session.read()} />
    </>,
  );
  const refresh = () =>
    view.rerender(
      <>
        <Transport session={session} now={session.read()} />
        <AskBox session={session} now={session.read()} />
      </>,
    );
  session.subscribe(refresh);
  return view;
};

const heard = () => {
  const { timeline, heard } = session.read();
  return timeline.lines[heard.index];
};

const ask = async (text: string) => {
  const user = userEvent.setup();
  session.play();
  show();
  await user.type(screen.getByLabelText("Your question"), text);
  await user.click(screen.getByRole("button", { name: "Ask" }));
  return user;
};

const finishSentence = async () => {
  sound.finishLine();
  await settle();
};

describe("canned question screens [M6.9] [PLY-017]", () => {
  test("not covered shows the reason, and nothing is added [M6.9]", async () => {
    await ask("Who keeps the pre-approved list?");
    await finishSentence();
    server.question = {
      ...question("q", "not_covered", {
        reason: "not_in_documents",
        text: "The policy does not say.",
      }),
      say: [
        {
          speaker_id: "host_a",
          text: "The policy does not say.",
          render: playlist().items[0]?.render ?? null,
        },
      ],
    };
    await clock.pass(400);
    expect(screen.getByText("Not in the documents")).toBeDefined();
    expect(screen.getByText("The policy does not say.")).toBeDefined();
    expect(session.read().timeline.added).toBe(0);
  });

  test("an unknown question shows that this demonstration has no prepared answer [M6.9]", async () => {
    await ask("What is the weather?");
    await finishSentence();
    server.question = question("q", "not_covered", {
      reason: "no_prepared_answer",
    });
    await clock.pass(400);
    expect(
      screen.getByText("There is no prepared answer to that"),
    ).toBeDefined();
  });

  test("part covered shows what the documents do say, with Example answer [M6.9] [PLY-017]", async () => {
    await ask("Who writes the spec, and who approves it?");
    await finishSentence();
    server.playlist = playlist([mine], 2);
    server.question = question("q", "inserted", {
      coverage: "part",
      text: "A person approves the spec. The policy does not say who must write it.",
    });
    await clock.pass(400);
    expect(screen.getByText("Part covered")).toBeDefined();
    expect(
      screen.getByText(
        "A person approves the spec. The policy does not say who must write it.",
      ),
    ).toBeDefined();
    expect(screen.getByText("Example answer")).toBeDefined();
    expect(session.read().timeline.added).toBeGreaterThan(0);
  });

  test("text only shows the checked text and Example answer [M6.9] [PLY-017]", async () => {
    await ask("How long do I watch a release?");
    await finishSentence();
    server.question = question("q", "text_only", {
      text: "Watch it for 30 minutes after release.",
    });
    await clock.pass(400);
    expect(screen.getByText("Answer ready, audio failed")).toBeDefined();
    expect(
      screen.getByText("Watch it for 30 minutes after release."),
    ).toBeDefined();
    expect(screen.getByText("Example answer")).toBeDefined();
    expect(
      screen.getByRole("button", { name: "Try audio again" }),
    ).toBeDefined();
  });

  test("failed shows try again, and nothing is added [M6.9]", async () => {
    await ask("What happens when everything breaks?");
    await finishSentence();
    server.question = question("q", "failed");
    await clock.pass(400);
    expect(
      screen.getByText("Your question could not be answered"),
    ).toBeDefined();
    expect(screen.getByRole("button", { name: "Try again" })).toBeDefined();
    expect(session.read().timeline.added).toBe(0);
  });

  test("a slow answer takes longer, then is offered as a late answer [M6.9] [PLY-012]", async () => {
    await ask("Who has to review my change?");
    await finishSentence();
    await clock.pass(PATIENCE_MS + 50);
    expect(screen.getByText("Your podcast has resumed")).toBeDefined();
    expect(sound.playing).toBe(true);
    server.playlist = playlist([mine], 2);
    server.question = question("q", "inserted");
    await clock.pass(400);
    expect(screen.getByText("Your answer is ready")).toBeDefined();
    expect(screen.getByRole("button", { name: "Play it" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Later" })).toBeDefined();
    expect(screen.getByText("Example answer")).toBeDefined();
  });

  test("a second question waits, and its notice says so [M6.9]", async () => {
    const user = await ask("One?");
    await user.type(screen.getByLabelText("Your question"), "Two?");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    expect(screen.getByText("One question at a time")).toBeDefined();
    expect(screen.getByText("Next: Two?")).toBeDefined();
    expect(api.ask).toHaveBeenCalledTimes(1);
  });

  test("an answered canned question is added to the copy [M6.9]", async () => {
    await ask("What counts as a standard change?");
    await finishSentence();
    server.playlist = playlist([mine], 2);
    server.question = question("q", "inserted");
    await clock.pass(400);
    expect(session.read().timeline.added).toBeGreaterThan(0);
    expect(
      session.read().timeline.lines.some((line) => line.question === "q"),
    ).toBe(true);
  });
});

describe("seek and play while an answer is prepared [PLY-011] [T-PLY-10] [M6.9]", () => {
  test("the listener can seek and play while checking [PLY-011]", async () => {
    const user = await ask("What?");
    await finishSentence();
    expect(screen.getByText("Looking for the answer")).toBeDefined();
    expect(sound.playing).toBe(false);
    await user.click(screen.getByRole("button", { name: "Play" }));
    expect(sound.playing).toBe(true);
    expect(session.read().notice?.kind).toBe("later");
    session.seek(4);
    expect(sound.playing).toBe(true);
  });

  test("T-PLY-10: ask, seek away, wait; notice appears, plays on request, returns to the saved word", async () => {
    const user = await ask("What?");
    await finishSentence();
    session.seek(7.5);
    session.play();
    const saved = {
      key: heard()?.key,
      word: session.read().heard.word,
      time: session.read().heard.time,
    };
    expect(session.read().notice?.kind).toBe("later");
    expect(sound.playing).toBe(true);
    server.playlist = playlist([mine], 2);
    server.question = question("q", "inserted");
    await clock.pass(400);
    await waitFor(() => {
      expect(screen.getByText("Your answer is ready")).toBeDefined();
    });
    expect(screen.getByRole("button", { name: "Play it" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Later" })).toBeDefined();
    // The late answer is offered, never played without being asked for.
    expect(heard()?.key).not.toBe("q-ack:s1");
    await user.click(screen.getByRole("button", { name: "Play it" }));
    expect(heard()?.key).toBe("q-ack:s1");
    sound.finishLine();
    sound.finishLine();
    expect(heard()?.key).toBe(saved.key);
    expect(session.read().heard.word).toBe(saved.word);
  });
});
