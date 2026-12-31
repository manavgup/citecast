import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { playlist } from "@/lib/samples";
import type { Playlist } from "@/lib/types";

import { Episodes } from "./episodes";
import { Listen } from "./listen";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

class SilentAudio {
  preload = "";
  src = "";
  currentTime = 0;
  playbackRate = 1;
  defaultPlaybackRate = 1;
  preservesPitch = true;
  paused = true;
  ended = false;
  error = null;
  play() {
    this.paused = false;
    return Promise.resolve();
  }
  pause() {
    this.paused = true;
  }
  load() {}
  setAttribute() {}
  removeAttribute() {}
  addEventListener() {}
}

class QuietEvents {
  readyState = 1;
  addEventListener() {}
  close() {}
}

function json(status: number, body: unknown) {
  return Promise.resolve({
    ok: status < 300,
    status,
    json: () => Promise.resolve(body),
  });
}

function serve(answers: Record<string, unknown>) {
  vi.stubGlobal("Audio", SilentAudio);
  vi.stubGlobal("EventSource", QuietEvents);
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      const key = Object.keys(answers).find((one) => path.startsWith(one));
      if (!key) return json(404, {});
      return json(200, answers[key]);
    }),
  );
}

function labelled(asked = false): Playlist {
  const one = playlist(asked ? [{ id: "q", after: ["a", 2] }] : []);
  one.segments.a![0] = {
    id: "s1",
    words: ["This", "is", "an", "AI-generated", "episode."],
    citations: [],
  };
  return one;
}

test("the list, the player and the first spoken line say AI-generated [T-PLY-18] [M6.17]", async () => {
  serve({
    "/api/episodes": {
      episodes: [
        {
          id: "one",
          title: "Sample",
          about: "",
          chapters: 3,
          duration_ms: 251_000,
          percent: 40,
        },
        {
          id: "two",
          title: "Another",
          about: "",
          chapters: 2,
          duration_ms: 120_000,
          percent: null,
        },
      ],
    },
  });
  const list = render(<Episodes />);
  await screen.findByRole("heading", { name: "Sample" });
  const cards = list.container.querySelectorAll(".episode");
  expect(cards).toHaveLength(2);
  for (const card of cards) {
    expect(within(card as HTMLElement).getByText("AI-generated")).toBeDefined();
  }
  list.unmount();

  serve({
    "/api/episode-versions/one/branch": { branch_id: "branch" },
    "/api/branches/branch/playlist": labelled(),
    "/api/branches/branch/progress": { position: null },
  });
  render(<Listen version="one" />);
  await screen.findByRole("heading", { name: "Sample" });
  const head = document.querySelector(".player-head");
  expect(head).not.toBeNull();
  expect(within(head as HTMLElement).getByText("AI-generated")).toBeDefined();
  const first = document.querySelector(".said");
  expect(first?.textContent).toMatch(/AI-generated/);
});

test("canned answers show Example answer [M6.17]", async () => {
  serve({
    "/api/episode-versions/one/branch": { branch_id: "branch" },
    "/api/branches/branch/playlist": labelled(true),
    "/api/branches/branch/progress": { position: null },
  });
  render(<Listen version="one" />);
  const answer = await screen.findByRole("region", {
    name: "Your question: Question q?",
  });
  expect(
    within(answer).getByText("Example answer", { exact: true }),
  ).toBeDefined();
  expect(
    within(answer).queryByText(
      "Checked against sources by AI. Not expert-reviewed.",
    ),
  ).toBeNull();
});
