import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import { SilentSound, TestClock, type Fake } from "@/lib/samples";
import { Session } from "@/lib/session";
import { buildTimeline } from "@/lib/timeline";
import type { Item, Origin, Playlist, Question } from "@/lib/types";

import { askedRanges, questionName, Transport } from "./transport";

afterEach(cleanup);

const css = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), "../app/globals.css"),
  "utf8",
);

/** One second for each sentence, so times on the copy are easy to read. */
const SECOND = 1000;

function line(
  segment: string,
  chapter: number,
  sentences: number,
  more: Partial<Item> = {},
): Item {
  return {
    id: `${segment}:0`,
    segment_version_id: segment,
    speaker_id: "host_a",
    origin: "script",
    chapter,
    sentences: [0, sentences],
    question_id: null,
    reviewed: true,
    render: {
      id: segment,
      url: `/files/${segment}`,
      voice: "warm",
      duration_ms: sentences * SECOND,
      sentences: Array.from({ length: sentences }, (_, n) => ({
        id: `s${n + 1}`,
        start_ms: n * SECOND,
        words: [[n * SECOND, n * SECOND + 400]],
      })),
    },
    ...more,
  };
}

function spoken(id: string, origin: Origin, chapter: number): Item {
  return line(`${id}-${origin}`, chapter, 1, {
    origin,
    question_id: id,
    speaker_id: "host_b",
    render: {
      id: `${id}-${origin}`,
      url: `/files/${id}-${origin}`,
      voice: "bright",
      duration_ms: origin === "answer" ? 4000 : 1000,
      sentences: [
        {
          id: "s1",
          start_ms: 0,
          words: [[0, 400]],
        },
      ],
    },
  });
}

function asked(
  id: string,
  text: string,
  chapter: number,
): { items: Item[]; question: Question } {
  return {
    items: [
      spoken(id, "acknowledgement", chapter),
      spoken(id, "answer", chapter),
      spoken(id, "bridge", chapter),
    ],
    question: {
      question_id: id,
      state: "inserted",
      text,
      parent_question_id: null,
      anchor: { segment_version_id: "c1", sentence_id: "s32", word: 0 },
      result: {},
      say: [],
    },
  };
}

/**
 * Chapter 1 is 50 s of script. Questions asked at 0:32 and 0:33 land one
 * second apart on the original, then the first answer pushes the second later
 * on the copy. A third question sits in chapter 3.
 */
export function copyWithCloseQuestions(): Playlist {
  const first = asked("q32", "What counts as a standard change?", 1);
  const second = asked("q33", "Who keeps the pre-approved list?", 1);
  const third = asked("q3", "Who reviews a pull request?", 3);
  const items: Item[] = [
    line("c1a", 1, 32),
    ...first.items,
    line("c1b", 1, 1),
    ...second.items,
    line("c1c", 1, 17),
    line("c2", 2, 20),
    line("c3a", 3, 8),
    ...third.items,
    line("c3b", 3, 12),
  ];
  const segments: Playlist["segments"] = {};
  for (const item of items)
    segments[item.segment_version_id] = (item.render?.sentences ?? []).map(
      ({ id }) => ({
        id,
        words: [`${item.segment_version_id}.${id}`],
        citations: [],
      }),
    );
  return {
    branch_id: "branch",
    version: 1,
    newer_version_id: null,
    title: "Sample",
    about: "",
    chapters: [
      { number: 1, title: "Write the spec", audio: null },
      { number: 2, title: "Choose the right path", audio: null },
      { number: 3, title: "Review and release", audio: null },
    ],
    voices: {},
    items,
    segments,
    passages: {},
    suggestions: [],
    made_from_documents: false,
    asking: "on",
    voice: false,
    questions: [first.question, second.question, third.question],
  };
}

function open(playlist: Playlist) {
  const sound = new SilentSound();
  const clock = new TestClock();
  const api = {
    follow: () => () => {},
    saveProgress: async () => {},
  } as unknown as Fake;
  const session = new Session(api, sound, playlist, "device", null, clock);
  return { session };
}

function phoneCssHides(selector: string) {
  const phone = css.split("@media (max-width: 760px)")[1] ?? "";
  const block = phone.split("@media")[0] ?? phone;
  const rule = new RegExp(
    `${selector.replace(".", "\\.")}[^{]*\\{[^}]*display:\\s*none`,
  );
  return rule.test(block);
}

describe("timeline chapter scale, whole episode and question marks [T-PLY-11] [PLY-013] [M6.4]", () => {
  test.each([1280, 390])(
    "questions at 0:32, 0:33 and in chapter 3 are each visible, labelled and selectable at %i pixels",
    async (width) => {
      const user = userEvent.setup();
      Object.defineProperty(window, "innerWidth", {
        configurable: true,
        value: width,
      });
      const playlist = copyWithCloseQuestions();
      const { session } = open(playlist);
      const timeline = buildTimeline(playlist);
      const ranges = askedRanges(session.read());
      expect(ranges).toHaveLength(3);
      expect(ranges[0]?.at).toBeCloseTo(32);
      expect(ranges[1]?.at).toBeGreaterThan(32);
      expect(ranges[2]?.chapter).toBe(3);

      const view = render(<Transport session={session} now={session.read()} />);
      view.container.style.width = `${width}px`;

      expect(
        screen.getByRole("slider", { name: "Place in this chapter" }),
      ).toBeTruthy();
      expect(screen.getByRole("group", { name: "Whole episode" })).toBeTruthy();
      expect(
        screen
          .getByRole("slider", { name: "Place in this chapter" })
          .getAttribute("aria-valuetext"),
      ).toContain("chapter 1, Write the spec");

      const labels = [
        [
          ranges[0]!,
          questionName(ranges[0]!.at, "What counts as a standard change?"),
        ],
        [
          ranges[1]!,
          questionName(ranges[1]!.at, "Who keeps the pre-approved list?"),
        ],
        [
          ranges[2]!,
          questionName(ranges[2]!.at, "Who reviews a pull request?"),
        ],
      ] as const;

      for (const [range, name] of labels) {
        const mark = screen.getByRole("button", { name });
        expect(mark).toBeTruthy();
        expect(mark.closest("[hidden]")).toBeNull();
        expect(
          view.container.querySelector(
            `[data-question="${range.question.question_id}"]`,
          ),
        ).toBeTruthy();
      }

      const chapterMarks = view.container.querySelectorAll(
        ".slider [data-question]",
      );
      expect(chapterMarks.length).toBeGreaterThanOrEqual(2);
      const episodeMarks = view.container.querySelectorAll(
        ".whole-episode [data-question]",
      );
      expect(episodeMarks).toHaveLength(3);

      const seek = vi.spyOn(session, "seek");
      for (const [range, name] of labels) {
        await user.click(screen.getByRole("button", { name }));
        expect(seek).toHaveBeenCalledWith(range.at + 0.01);
      }

      await user.tab();
      const first = screen.getByRole("button", { name: labels[0][1] });
      first.focus();
      seek.mockClear();
      await user.keyboard("{Enter}");
      expect(seek).toHaveBeenCalledWith(ranges[0]!.at + 0.01);

      expect(timeline.chapters).toHaveLength(3);
    },
  );

  test("the phone layout keeps the chapter scale, the whole episode and the question labels", () => {
    expect(phoneCssHides(".slider")).toBe(false);
    expect(phoneCssHides(".marks")).toBe(false);
    expect(phoneCssHides(".parts")).toBe(false);
    expect(phoneCssHides(".whole-episode")).toBe(false);
    expect(phoneCssHides(".head")).toBe(false);
  });
});
