import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { playlist, question } from "@/lib/samples";
import type { Session, Snapshot } from "@/lib/session";
import { buildTimeline } from "@/lib/timeline";
import { Transcript } from "./transcript";

afterEach(cleanup);

const LABEL = /Checked against sources by AI. Not expert-reviewed./;
const EXAMPLE = /Example answer/;

test.each([
  [true, LABEL, EXAMPLE],
  [false, EXAMPLE, LABEL],
])(
  "made from documents: %s. Every answer has its own label [M9.5] [T-ASK-04]",
  (made, there, never) => {
    const copy = {
      ...playlist([
        { id: "q", after: ["a", 1] },
        { id: "r", after: ["b", 1] },
      ]),
      made_from_documents: made,
      questions: ["q", "r"].map((id) =>
        question(id, "inserted", { test_model: made }),
      ),
    };
    const now = {
      playlist: copy,
      timeline: buildTimeline(copy),
      heard: { index: 0, word: 0, time: 0 },
    } as unknown as Snapshot;
    render(
      <Transcript
        session={{} as Session}
        now={now}
        following={false}
        onScrollAway={vi.fn()}
        onCite={vi.fn()}
      />,
    );
    for (const id of ["q", "r"]) {
      const answer = within(
        screen.getByRole("region", { name: `Your question: Question ${id}?` }),
      );
      answer.getByText(there);
      expect(answer.queryByText(never)).toBeNull();
      expect(answer.queryAllByText("Test model")).toHaveLength(made ? 1 : 0);
    }
  },
);
