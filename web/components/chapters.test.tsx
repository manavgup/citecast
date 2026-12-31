import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { playlist } from "@/lib/samples";
import type { Snapshot } from "@/lib/session";
import { buildTimeline, clock } from "@/lib/timeline";

import { Chapters } from "./lists";
import { askedRanges } from "./transport";

afterEach(cleanup);

const asked = [{ id: "q", after: ["a", 2] as [string, number] }];

function snapshot(questions: Parameters<typeof playlist>[0] = []): Snapshot {
  const list = playlist(questions);
  return {
    playlist: list,
    timeline: buildTimeline(list),
    heard: { index: 0, word: 0, time: 0 },
    playing: false,
    ended: false,
    rate: 1,
    notice: null,
    problem: null,
    original: false,
    newerOffer: null,
    offer: null,
  };
}

describe("chapters tab by keyboard and screen reader [PLY-001] [M6.11]", () => {
  test("lists every chapter with its title, and marks the current one in text", () => {
    const now = snapshot();
    render(<Chapters now={now} onPlay={() => {}} />);

    expect(screen.getByRole("heading", { name: "Chapters" })).toBeDefined();
    expect(screen.getByText("1. One")).toBeDefined();
    expect(screen.getByText("2. Two")).toBeDefined();
    const current = screen.getByRole("listitem", { current: true });
    expect(current.textContent).toContain("1. One");
    expect(current.textContent).toContain("You are here");
    expect(
      screen
        .getByRole("listitem", { name: /2\. Two/ })
        .getAttribute("aria-current"),
    ).toBeNull();
  });

  test("Tab reaches each chapter jump, and Enter or Space plays it", async () => {
    const user = userEvent.setup();
    const play = vi.fn();
    const now = snapshot();
    render(<Chapters now={now} onPlay={play} />);

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Play chapter 1, One" }),
    );
    await user.keyboard("{Enter}");
    expect(play).toHaveBeenCalledWith(now.timeline.chapters[0]?.at);

    await user.tab();
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Play chapter 2, Two" }),
    );
    await user.keyboard(" ");
    expect(play).toHaveBeenCalledWith(now.timeline.chapters[1]?.at);
  });

  test("the current chapter follows the spoken line", () => {
    const now = snapshot();
    const second = now.timeline.lines.findIndex((line) => line.chapter === 2);
    render(
      <Chapters
        now={{ ...now, heard: { index: second, word: 0, time: 0 } }}
        onPlay={() => {}}
      />,
    );
    const current = screen.getByRole("listitem", { current: true });
    expect(current.textContent).toContain("2. Two");
    expect(current.textContent).toContain("You are here");
  });
});

describe("chapter times and question ranges [PLY-013] [M6.11]", () => {
  test("with no questions, each chapter shows its start and length", () => {
    const now = snapshot();
    render(<Chapters now={now} onPlay={() => {}} />);
    const [first, second] = now.timeline.chapters;
    expect(
      screen.getByText(`Whole episode ${clock(now.timeline.total)}`),
    ).toBeDefined();
    expect(
      screen.getByText(
        `${clock(first?.at ?? 0)} · ${clock(first?.length ?? 0)} long`,
      ),
    ).toBeDefined();
    expect(
      screen.getByText(
        `${clock(second?.at ?? 0)} · ${clock(second?.length ?? 0)} long`,
      ),
    ).toBeDefined();
    expect(screen.queryByText(/added/)).toBeNull();
  });

  test("after a question, times include the added length and later chapters move", () => {
    const plain = snapshot();
    const now = snapshot(asked);
    render(<Chapters now={now} onPlay={() => {}} />);

    const first = now.timeline.chapters[0];
    const second = now.timeline.chapters[1];
    const original = first
      ? now.timeline.lines
          .filter((line) => line.chapter === 1 && line.origin === "script")
          .reduce((sum, line) => sum + line.end - line.start, 0)
      : 0;
    const added = (first?.length ?? 0) - original;

    expect(
      screen.getByText(
        `Whole episode ${clock(now.timeline.total)} (${clock(now.timeline.original)} + ${clock(now.timeline.added)})`,
      ),
    ).toBeDefined();
    expect(
      screen.getByText(
        `${clock(first?.at ?? 0)} · ${clock(first?.length ?? 0)} long (${clock(original)} + ${clock(added)})`,
      ),
    ).toBeDefined();
    expect(second?.at).toBeGreaterThan(plain.timeline.chapters[1]?.at ?? 0);
    expect(
      screen.getByText(
        `${clock(second?.at ?? 0)} · ${clock(second?.length ?? 0)} long`,
      ),
    ).toBeDefined();
    expect(screen.getByText("Times include your own questions.")).toBeDefined();
  });

  test("each question is a labelled range that can be chosen", async () => {
    const user = userEvent.setup();
    const play = vi.fn();
    const now = snapshot(asked);
    const [range] = askedRanges(now);
    render(<Chapters now={now} onPlay={play} />);

    const jump = screen.getByRole("button", {
      name: `Your question at ${clock(range?.at ?? 0)}, ${range?.question.text}`,
    });
    expect(jump.textContent).toContain(range?.question.text ?? "");
    expect(jump.textContent).toContain(clock(range?.at ?? 0));
    await user.click(jump);
    expect(play).toHaveBeenCalledWith((range?.at ?? 0) + 0.01);
  });
});
