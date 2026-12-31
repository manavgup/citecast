import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import { playlist } from "@/lib/samples";
import { Listen } from "./listen";

vi.mock("@/lib/sound", async () => {
  const samples = await import("@/lib/samples");
  return { TwoElements: samples.SilentSound };
});

const place = {
  segment_version_id: "b",
  sentence_id: "s2",
  word: 1,
};

const api = vi.hoisted(() => ({
  open: vi.fn(async () => "branch"),
  playlist: vi.fn(async () => ({
    ...playlist(),
    title: "Sample",
    about: "A sample.",
  })),
  progress: vi.fn(async () => ({
    position: place as typeof place | null,
    other_device: null,
  })),
  follow: vi.fn(() => () => {}),
  saveProgress: vi.fn(async () => {}),
  ask: vi.fn(),
  question: vi.fn(),
  cancel: vi.fn(),
  retry: vi.fn(),
  remove: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  api,
  ApiError: class ApiError extends Error {
    constructor(
      readonly status: number,
      readonly code: string,
    ) {
      super(code);
    }
  },
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

test("after a saved place, the player offers Resume and stays paused [PLY-006] [M6.2]", async () => {
  const user = userEvent.setup();
  render(<Listen version="one" />);
  await screen.findByRole("heading", { name: "Sample" });
  expect(screen.getByText("AI-generated")).toBeDefined();
  expect(screen.getByRole("button", { name: "Resume" })).toBeDefined();
  expect(screen.getByRole("button", { name: "Play" })).toBeDefined();

  await user.click(
    screen.getByRole("button", { name: "Start from the beginning" }),
  );
  expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
});

test("a first visit has no resume offer, and the list label is on the player [PLY-020] [M6.2]", async () => {
  api.progress.mockResolvedValueOnce({ position: null, other_device: null });
  render(<Listen version="one" />);
  await screen.findByRole("heading", { name: "Sample" });
  expect(screen.getByText("AI-generated")).toBeDefined();
  expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
});
