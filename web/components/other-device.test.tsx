import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { playlist } from "@/lib/samples";
import { Listen } from "./listen";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const copy = playlist();
const saved = {
  segment_version_id: "b",
  sentence_id: "s2",
  word: 1,
};
const other = {
  segment_version_id: "c",
  sentence_id: "s1",
  word: 0,
};

function server(progress: {
  position: typeof saved | null;
  other_device: typeof other | null;
}) {
  const fetch = vi.fn((path: string, init?: { method?: string }) => {
    const method = init?.method ?? "GET";
    const answers: Record<string, [number, unknown]> = {
      "POST /api/episode-versions/one/branch": [200, { branch_id: "branch" }],
      "GET /api/branches/branch/playlist": [200, copy],
      "GET /api/branches/branch/progress?device_id=device-1": [200, progress],
      "PUT /api/branches/branch/progress": [204, null],
    };
    const [status, body] = answers[`${method} ${path}`] ?? [404, {}];
    return Promise.resolve({
      ok: status < 300,
      status,
      json: () => Promise.resolve(body),
    });
  });
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal(
    "EventSource",
    class {
      addEventListener() {}
      close() {}
      readyState = 1;
    },
  );
  vi.stubGlobal(
    "Audio",
    class {
      preload = "";
      src = "";
      paused = true;
      ended = false;
      playbackRate = 1;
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
      removeEventListener() {}
    },
  );
  localStorage.setItem("citecast-device", "device-1");
  return fetch;
}

test("after opening with a saved place, the player offers to resume [T-PLY-06] [PLY-006] [M6.15]", async () => {
  server({ position: saved, other_device: null });
  render(<Listen version="one" />);
  const resume = await screen.findByRole("button", { name: "Resume" });
  expect(screen.getByText(/Resume at the last saved word/)).toBeDefined();
  fireEvent.click(resume);
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull(),
  );
});

test("another device is offered, and this place stays until the listener chooses [T-PLY-06] [M6.15]", async () => {
  server({ position: saved, other_device: other });
  render(<Listen version="one" />);
  const go = await screen.findByRole("button", {
    name: "Continue from the other device",
  });
  expect(screen.getByRole("button", { name: "Stay here" })).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Stay here" }));
  await waitFor(() => expect(go.isConnected).toBe(false));
});
