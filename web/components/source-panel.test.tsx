import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { playlist } from "@/lib/samples";
import type { Playlist } from "@/lib/types";

import { Listen } from "./listen";

vi.mock("@/lib/sound", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/sound")>();
  const { SilentSound } = await import("@/lib/samples");
  return { ...actual, TwoElements: SilentSound };
});

const QUOTE = "Every change starts with a written spec.";

function cited(): Playlist {
  const list = playlist();
  const first = list.segments.a?.[0];
  if (first) first.citations = ["p1"];
  list.passages = {
    p1: {
      id: "p1",
      heading: "1. Before you start",
      text: QUOTE,
      page: 2,
      source: "Example change policy",
      url: "https://example.test/policy.pdf",
    },
  };
  return list;
}

class FakeEvents {
  addEventListener() {}
  close() {}
  readyState = 1;
}

function serve(body: Playlist) {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string, init?: { method?: string }) => {
      const method = init?.method ?? "GET";
      if (method === "POST" && path.endsWith("/branch"))
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ branch_id: "branch" }),
        });
      if (method === "GET" && path.endsWith("/playlist"))
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => body,
        });
      if (method === "GET" && path.includes("/progress"))
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ position: null }),
        });
      return Promise.resolve({
        ok: true,
        status: 204,
        json: async () => undefined,
      });
    }),
  );
}

beforeEach(() => {
  vi.stubGlobal("EventSource", FakeEvents);
  serve(cited());
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function openPlayer() {
  render(<Listen version="one" />);
  await screen.findByRole("button", { name: "Slide 2" });
}

describe("source panel [T-PLY-16] [PLY-019] [M6.6]", () => {
  test("opening a citation while playing shows the quoted passage and the audio continues", async () => {
    const user = userEvent.setup();
    await openPlayer();
    await user.click(screen.getByRole("button", { name: "Play" }));
    expect(screen.getByRole("button", { name: "Pause" })).toBeDefined();

    await user.click(screen.getByRole("button", { name: "Slide 2" }));
    const panel = await screen.findByRole("complementary", { name: "Source" });
    expect(within(panel).getByText(QUOTE)).toBeDefined();
    expect(within(panel).getByText("1. Before you start")).toBeDefined();
    expect(screen.getByRole("button", { name: "Pause" })).toBeDefined();
    expect(screen.queryByRole("button", { name: "Play" })).toBeNull();
  });

  test("the source panel can be hidden and shown again without stopping the audio", async () => {
    const user = userEvent.setup();
    await openPlayer();
    await user.click(screen.getByRole("button", { name: "Play" }));
    await user.click(screen.getByRole("button", { name: "Slide 2" }));
    await screen.findByText(QUOTE);

    await user.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => {
      expect(screen.queryByText(QUOTE)).toBeNull();
    });
    expect(screen.getByRole("button", { name: "Pause" })).toBeDefined();

    await user.click(screen.getByRole("button", { name: "Show source" }));
    expect(await screen.findByText(QUOTE)).toBeDefined();
    expect(screen.getByRole("button", { name: "Pause" })).toBeDefined();
  });

  test("show and hide work by keyboard", async () => {
    const user = userEvent.setup();
    await openPlayer();
    await user.click(screen.getByRole("button", { name: "Play" }));

    screen.getByRole("button", { name: "Slide 2" }).focus();
    await user.keyboard("{Enter}");
    const panel = await screen.findByRole("complementary", { name: "Source" });
    expect(within(panel).getByText(QUOTE)).toBeDefined();

    screen.getByRole("button", { name: "Close" }).focus();
    await user.keyboard("{Enter}");
    await waitFor(() => {
      expect(
        screen.queryByRole("complementary", { name: "Source" }),
      ).toBeNull();
    });

    screen.getByRole("button", { name: "Show source" }).focus();
    await user.keyboard(" ");
    expect(
      await screen.findByRole("complementary", { name: "Source" }),
    ).toBeDefined();
    expect(screen.getByRole("button", { name: "Pause" })).toBeDefined();
  });
});
