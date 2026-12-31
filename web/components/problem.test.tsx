import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { playlist } from "@/lib/samples";
import type { Notice, Problem, Session, Snapshot } from "@/lib/session";
import { AskBox } from "./ask-box";

afterEach(cleanup);

const show = (problem: Problem | null, notice: Notice | null = null) => {
  const session = {
    play: vi.fn(),
    pause: vi.fn(),
    skipPart: vi.fn(),
    retry: vi.fn(),
    ask: vi.fn(),
    dismissProblem: vi.fn(),
    microphoneRefused: vi.fn(),
  };
  const now = {
    problem,
    notice,
    playlist: playlist(),
    playing: true,
  } as unknown as Snapshot;
  render(<AskBox session={session as unknown as Session} now={now} />);
  return session;
};

test.each([
  ["waiting", "Waiting for the next part", "Pause", "pause"],
  ["blocked", "Press Play to start", "Play", "play"],
  ["failed", "This part could not load", "Try again", "play"],
  ["failed", "This part could not load", "Skip this part", "skipPart"],
] as const)(
  "%s says “%s”, with “%s” [M6.14]",
  (problem, title, button, act) => {
    const session = show(problem);
    screen.getByText(title);
    fireEvent.click(screen.getByRole("button", { name: button }));
    expect(session[act]).toHaveBeenCalledOnce();
  },
);

test("without access, there is a way back and nothing to ask [M6.14]", () => {
  show("removed");
  screen.getByText("You no longer have access");
  const back = screen.getByRole("link", { name: "Back to episodes" });
  expect(back.getAttribute("href")).toBe("/");
  expect(screen.queryByRole("textbox")).toBeNull();
});

test("a question that was not sent keeps its text, also during a problem [M6.14]", () => {
  const unsent = { text: "What?", request: "1", anchor: {} as never };
  const session = show("waiting", {
    kind: "failed",
    text: "What?",
    question: null,
    unsent,
  });
  screen.getByText("Waiting for the next part");
  screen.getByText("Your question could not be sent");
  fireEvent.click(screen.getByRole("button", { name: "Send again" }));
  expect(session.retry).toHaveBeenCalledWith(null, "What?");
});

test("a refused microphone is explained, and the text box is ready [M6.14]", () => {
  show("microphone");
  screen.getByText("The microphone was refused");
  expect(screen.getByRole("textbox", { name: "Your question" })).toBe(
    document.activeElement,
  );
});
