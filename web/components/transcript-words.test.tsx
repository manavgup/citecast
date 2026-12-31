import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useState, useSyncExternalStore } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  playlist as sample,
  SilentSound,
  TestClock,
  type Fake,
} from "@/lib/samples";
import { Session } from "@/lib/session";
import { buildTimeline } from "@/lib/timeline";
import type { Playlist } from "@/lib/types";

import { Transcript } from "./transcript";
import { Button } from "./ui";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

beforeEach(() => {
  window.scrollBy = () => {};
});

function fakeApi(list: Playlist): Fake {
  return {
    signIn: async () => {},
    signOut: async () => {},
    me: async () => ({ name: "ana" }),
    episodes: async () => [],
    open: async () => "branch",
    playlist: async () => list,
    ask: async () => "q",
    question: async () => list.questions[0]!,
    cancel: async () => ({ state: "cancelled" }),
    retry: async () => ({}),
    remove: async () => ({}),
    follow: () => () => {},
    progress: async () => null,
    saveProgress: async () => {},
  } as unknown as Fake;
}

/** More words than the short sample, with a split segment and an answer in the copy. */
function longCopy(): Playlist {
  const base = sample([{ id: "q", after: ["a", 1] }]);
  const words = (segment: string, sentence: string, n: number) =>
    Array.from({ length: n }, (_, i) => `${segment}.${sentence}.${i + 1}`);
  const sentences = (segment: string, count: number, width: number) =>
    Array.from({ length: count }, (_, n) => ({
      id: `s${n + 1}`,
      words: words(segment, `s${n + 1}`, width),
      citations: [] as string[],
    }));
  const render = (id: string, count: number, width: number) => ({
    id,
    url: `/files/${id}?signature=1`,
    voice: "warm",
    duration_ms: count * width * 400,
    sentences: Array.from({ length: count }, (_, n) => ({
      id: `s${n + 1}`,
      start_ms: n * width * 400,
      words: Array.from({ length: width }, (_, w) => {
        const from = (n * width + w) * 400;
        return [from, from + 300] as [number, number];
      }),
    })),
  });
  const extra = ["d", "e", "f"].map((name, n) => ({
    id: `${name}:0`,
    segment_version_id: name,
    speaker_id: n % 2 ? "host_b" : "host_a",
    origin: "script" as const,
    chapter: 2,
    sentences: [0, 8] as [number, number],
    question_id: null,
    reviewed: true,
    render: render(name, 8, 3),
  }));
  const segments = { ...base.segments };
  for (const item of extra)
    segments[item.segment_version_id] = sentences(
      item.segment_version_id,
      8,
      3,
    );
  return {
    ...base,
    items: [...base.items, ...extra],
    segments,
    chapters: [base.chapters[0]!, { number: 2, title: "Two", audio: null }],
  };
}

function open(list: Playlist) {
  const sound = new SilentSound();
  const session = new Session(
    fakeApi(list),
    sound,
    list,
    "device",
    null,
    new TestClock(),
  );
  return { session, sound };
}

function Harness({ session }: { session: Session }) {
  const now = useSyncExternalStore(
    session.subscribe,
    session.read,
    session.read,
  );
  const [following, setFollowing] = useState(true);
  return (
    <div>
      <div className="deck">
        {following ? null : (
          <Button onClick={() => setFollowing(true)}>
            Back to current word
          </Button>
        )}
      </div>
      <div className="ask" />
      <Transcript
        session={session}
        now={now}
        following={following}
        onScrollAway={() => setFollowing(false)}
        onCite={() => {}}
      />
    </div>
  );
}

describe("select a transcript word [T-PLY-03] [PLY-003] [M6.5]", () => {
  test("50 random words, including answers and split segments, start playback there", async () => {
    const list = longCopy();
    const { session } = open(list);
    const { lines } = buildTimeline(list);
    const places = lines.flatMap((line, index) =>
      line.words.map((text, word) => ({ index, word, text, line })),
    );
    expect(places.length).toBeGreaterThanOrEqual(50);
    expect(lines.some((line) => line.question === "q")).toBe(true);
    expect(
      lines.some((line) => line.segment === "a" && line.sentence === "s2"),
    ).toBe(true);

    render(<Harness session={session} />);
    const words = () => [...document.querySelectorAll<HTMLElement>(".w")];
    expect(words()).toHaveLength(places.length);
    const picks = Array.from({ length: 50 }, (_, n) => (n * 7) % places.length);
    for (const at of picks) {
      const place = places[at]!;
      session.pause();
      fireEvent.click(words()[at]!);
      await waitFor(() => {
        expect(session.read().playing).toBe(true);
        expect(session.read().heard.index).toBe(place.index);
        expect(session.read().heard.word).toBe(place.word);
      });
    }
  });

  test("arrow keys move by word and Enter plays from that word", async () => {
    const list = longCopy();
    const { session } = open(list);
    render(<Harness session={session} />);
    const first = screen
      .getAllByRole("button")
      .find((one) => one.classList.contains("w"));
    expect(first).toBeDefined();
    first!.focus();
    fireEvent.keyDown(first!, { key: "ArrowRight" });
    const next = document.activeElement as HTMLElement;
    expect(next.classList.contains("w")).toBe(true);
    fireEvent.keyDown(next, { key: "Enter" });
    await waitFor(() => expect(session.read().playing).toBe(true));
    expect(session.read().heard.word).toBe(1);
  });
});

describe("follow the voice until the listener scrolls [T-PLY-12] [PLY-015] [M6.5]", () => {
  test("scrolling stops following, and Back to current word returns", async () => {
    const { session } = open(longCopy());
    session.play();
    render(<Harness session={session} />);
    expect(
      screen.queryByRole("button", { name: "Back to current word" }),
    ).toBeNull();
    await act(async () => {
      await new Promise((resolve) =>
        requestAnimationFrame(() => resolve(null)),
      );
    });

    fireEvent.wheel(document.querySelector(".transcript")!);
    expect(
      await screen.findByRole("button", { name: "Back to current word" }),
    ).toBeDefined();

    fireEvent.click(
      screen.getByRole("button", { name: "Back to current word" }),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Back to current word" }),
      ).toBeNull(),
    );
  });

  test("Page Down also stops following", async () => {
    const { session } = open(longCopy());
    render(<Harness session={session} />);
    await act(async () => {
      await new Promise((resolve) =>
        requestAnimationFrame(() => resolve(null)),
      );
    });
    fireEvent.keyDown(window, { key: "PageDown" });
    expect(
      await screen.findByRole("button", { name: "Back to current word" }),
    ).toBeDefined();
  });
});

describe("a hidden tab stops highlighting [M6.5]", () => {
  test("the marked word stays put until the tab is shown again", async () => {
    const { session } = open(longCopy());
    session.play();
    render(<Harness session={session} />);
    const marked = () => document.querySelector(".w.on")?.textContent;
    const before = marked();
    expect(before).toBeTruthy();

    let hidden = true;
    Object.defineProperty(document, "hidden", {
      configurable: true,
      get: () => hidden,
    });
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    session.goToWord(0, 1);
    expect(marked()).toBe(before);

    hidden = false;
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await waitFor(() => expect(marked()).not.toBe(before));
  });
});

describe("missing word times [M6.5]", () => {
  test("the whole line is highlighted when timings are missing", () => {
    const list = longCopy();
    const broken = structuredClone(list);
    const first = broken.items[0]!;
    first.render!.sentences[0]!.words = [];
    const { session } = open(broken);
    render(<Harness session={session} />);
    const line = session.read().timeline.lines[0]!;
    const marked = [...document.querySelectorAll(".w")]
      .slice(0, line.words.length)
      .map((word) => word.classList.contains("on"));
    expect(marked.every(Boolean)).toBe(true);
    expect(screen.getByRole("status").textContent).toMatch(
      /times are missing/i,
    );
  });
});
