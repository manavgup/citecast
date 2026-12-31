import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError } from "@/lib/api";
import {
  playlist,
  question,
  SilentSound,
  TestClock,
  type Fake,
} from "@/lib/samples";
import { Session } from "@/lib/session";
import type { Playlist, Question } from "@/lib/types";

import { MyQuestions } from "./lists";

let sound: SilentSound;
let session: Session;
let server: { playlist: Playlist; question: Question };
let api: { [K in keyof Fake]: ReturnType<typeof vi.fn> & Fake[K] };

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
  } as unknown as Fake;
  api = Object.fromEntries(
    Object.entries(fake).map(([name, run]) => [name, vi.fn(run as never)]),
  ) as never;
  session = new Session(api, sound, server.playlist, "device", null, clock);
});

const show = () => {
  const view = render(<MyQuestions session={session} now={session.read()} />);
  const refresh = () =>
    view.rerender(<MyQuestions session={session} now={session.read()} />);
  session.subscribe(refresh);
  return view;
};

const load = (asked: Parameters<typeof playlist>[0], version = 2) => {
  server.playlist = playlist(asked, version);
  session = new Session(
    api,
    sound,
    server.playlist,
    "device",
    null,
    new TestClock(),
  );
};

describe("my questions tab [BRN-006] [M6.10]", () => {
  test("lists each question with its state, and follow-ups under the question they follow", () => {
    load([
      { id: "q", after: ["a", 1] },
      { id: "f", after: ["a", 1], parent: "q" },
    ]);
    show();

    expect(screen.getByRole("heading", { name: "My questions" })).toBeDefined();
    expect(screen.getByText("Question q?")).toBeDefined();
    expect(screen.getByText("Question f?")).toBeDefined();
    expect(screen.getAllByText("Example answer")).toHaveLength(2);
    const follow = screen.getByRole("listitem", { name: /Question f/ });
    expect(follow.textContent).toMatch(/follow-up/);
    expect(follow.className).toMatch(/followup/);
    const items = screen
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(items[0]).toContain("Question q?");
    expect(items[1]).toContain("Question f?");
  });

  test("an empty tab says that questions will appear here", () => {
    show();
    expect(
      screen.getByText(
        "Questions you ask appear here. The answers join your own copy of the episode.",
      ),
    ).toBeDefined();
  });

  test("play, remove and retry work by keyboard, and each control names its question", async () => {
    const user = userEvent.setup();
    load([{ id: "q", after: ["a", 1] }]);
    show();

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Play answer, Question q?" }),
    );
    await user.keyboard("{Enter}");
    expect(session.read().playing).toBe(true);

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("button", {
        name: "Remove from my copy, Question q?",
      }),
    );
  });

  test("a text-only question can be removed from the tab", async () => {
    const user = userEvent.setup();
    server.playlist = {
      ...playlist(),
      questions: [
        question("t", "text_only", { text: "Watch it for 30 minutes." }),
      ],
    };
    session = new Session(
      api,
      sound,
      server.playlist,
      "device",
      null,
      new TestClock(),
    );
    show();
    expect(screen.getByText("Text only")).toBeDefined();
    expect(screen.getByText("Watch it for 30 minutes.")).toBeDefined();
    await user.click(
      screen.getByRole("button", {
        name: "Remove from my copy, Question t?",
      }),
    );
    expect(api.remove).toHaveBeenCalledWith("t", 1, false);
  });
});

describe("follow-up warning and remove [BRN-006] [T-BRN-06] [M6.10]", () => {
  const thread = [
    { id: "q", after: ["a", 1] as [string, number] },
    { id: "a", after: ["a", 1] as [string, number], parent: "q" },
    { id: "b", after: ["a", 1] as [string, number], parent: "q" },
  ];

  test("removing a question with follow-ups warns how many, and Keep leaves them", async () => {
    const user = userEvent.setup();
    load(thread);
    api.remove.mockRejectedValueOnce(
      new ApiError(409, "has_followups", { count: 2 }),
    );
    show();

    await user.click(
      screen.getByRole("button", {
        name: "Remove from my copy, Question q?",
      }),
    );
    expect(
      screen.getByText(
        "Its 2 follow-ups will be removed too. The podcast goes back to how it was.",
      ),
    ).toBeDefined();
    expect(screen.getByRole("button", { name: "Remove all" })).toBeDefined();

    await user.click(screen.getByRole("button", { name: "Keep" }));
    expect(session.read().notice).toBeNull();
    expect(screen.getByText("Question q?")).toBeDefined();
    expect(screen.getByText("Question a?")).toBeDefined();
    expect(api.remove).toHaveBeenCalledTimes(1);
  });

  test("one follow-up is named in the singular", async () => {
    const user = userEvent.setup();
    load([
      { id: "q", after: ["a", 1] },
      { id: "a", after: ["a", 1], parent: "q" },
    ]);
    api.remove.mockRejectedValueOnce(
      new ApiError(409, "has_followups", { count: 1 }),
    );
    show();
    await user.click(
      screen.getByRole("button", {
        name: "Remove from my copy, Question q?",
      }),
    );
    expect(
      screen.getByText(
        "Its 1 follow-up will be removed too. The podcast goes back to how it was.",
      ),
    ).toBeDefined();
  });

  test("Remove all takes the thread out, and the playlist matches one where it was never asked", async () => {
    const user = userEvent.setup();
    const original = playlist();
    load(thread);
    api.remove.mockImplementation(async (_id, _version, followups) => {
      if (!followups) throw new ApiError(409, "has_followups", { count: 2 });
      server.playlist = { ...original, version: 3 };
      return {};
    });
    show();

    await user.click(
      screen.getByRole("button", {
        name: "Remove from my copy, Question q?",
      }),
    );
    await user.click(screen.getByRole("button", { name: "Remove all" }));

    expect(api.remove).toHaveBeenLastCalledWith("q", 2, true);
    expect(session.read().playlist.items.map(content)).toEqual(
      original.items.map(content),
    );
    expect(
      screen.getByText(
        "Questions you ask appear here. The answers join your own copy of the episode.",
      ),
    ).toBeDefined();
  });

  test("the warning can be confirmed by keyboard", async () => {
    const user = userEvent.setup();
    load(thread);
    api.remove.mockImplementation(async (_id, _version, followups) => {
      if (!followups) throw new ApiError(409, "has_followups", { count: 2 });
      server.playlist = playlist([], 3);
      return {};
    });
    show();

    screen
      .getByRole("button", { name: "Remove from my copy, Question q?" })
      .focus();
    await user.keyboard("{Enter}");
    const confirm = screen.getByRole("button", { name: "Remove all" });
    confirm.focus();
    await user.keyboard("{Enter}");
    expect(api.remove).toHaveBeenLastCalledWith("q", 2, true);
  });
});

function content(item: Playlist["items"][number]) {
  return [
    item.chapter,
    item.segment_version_id,
    item.sentences,
    item.question_id,
  ];
}
