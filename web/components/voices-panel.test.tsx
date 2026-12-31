import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useSyncExternalStore } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { Api } from "@/lib/api";
import { playlist, SilentSound } from "@/lib/samples";
import { Session } from "@/lib/session";
import type { Playlist } from "@/lib/types";
import { VoicesPanel, VoicesProgress } from "./voices-panel";

const LABELS = {
  warm: "Warm, steady",
  bright: "Bright, curious",
  calm: "Calm, low",
};
const VOICES = Object.entries(LABELS).map(([id, label]) => ({
  id,
  label,
  preview: `/files/${id}`,
}));

/** The script has one speaker, so host B has nothing to say here. */
const inVoice = (voice: string, version: number, ready = 3): Playlist => {
  const copy = playlist([], version);
  const items = copy.items.map((item, n) => ({
    ...item,
    render: item.render && { ...item.render, voice: n < ready ? voice : "old" },
  }));
  return { ...copy, items, voices: { host_a: voice, host_b: "bright" } };
};

let server: Playlist;
let session: Session;
let sent: unknown[];
let offered: typeof VOICES;
let works: boolean;
/** What plays outside the podcast, and how to end it. */
let said: { files: string[]; end: () => void; stop: () => void }[];
const onClose = vi.fn();

function Panel() {
  const now = useSyncExternalStore(session.subscribe, session.read);
  return (
    <>
      <VoicesProgress session={session} now={now} />
      <VoicesPanel session={session} now={now} onClose={onClose} />
    </>
  );
}

beforeEach(() => {
  server = inVoice("warm", 1);
  sent = [];
  said = [];
  offered = VOICES;
  works = true;
  onClose.mockClear();
  const api = {
    playlist: async () => server,
    follow: () => () => {},
    saveProgress: async () => {},
  } as unknown as Api;
  session = new Session(api, new SilentSound(), server, "device");
  session.say = (files, _rate, end) => {
    const one = { files, end, stop: vi.fn() };
    said.push(one);
    return { play: () => {}, pause: () => {}, stop: one.stop };
  };
  vi.stubGlobal("fetch", async (_: string, init: RequestInit) => {
    if (init.method === "GET")
      return { ok: true, json: async () => ({ voices: offered }) };
    sent.push(JSON.parse(String(init.body)));
    server = inVoice("calm", 2, 1);
    return { ok: works, status: 500, json: async () => ({ version: 2 }) };
  });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const radio = (host: string, voice: string) =>
  screen
    .getAllByRole<HTMLInputElement>("radio", { name: voice })
    .find((one) => one.name === host) as HTMLInputElement;
const press = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name }));
const open = async () => {
  render(<Panel />);
  await screen.findAllByRole("radio");
};

test("it shows each host's voice, and saves another one [M6.12]", async () => {
  await open();
  expect(radio("host_a", LABELS.warm).checked).toBe(true);
  expect(radio("host_b", LABELS.bright).checked).toBe(true);
  fireEvent.click(radio("host_a", LABELS.calm));
  press("Done");
  await waitFor(() => expect(onClose).toHaveBeenCalled());
  const voices = { host_a: "calm", host_b: "bright" };
  expect(sent).toEqual([{ branch_version: 1, voices }]);
});

test("two hosts cannot share a voice [M6.12]", async () => {
  await open();
  fireEvent.click(radio("host_a", LABELS.bright));
  const done = screen.getByRole<HTMLButtonElement>("button", { name: "Done" });
  expect(done.disabled).toBe(true);
  expect(screen.getByRole("alert").textContent).toBe(
    "Both hosts cannot use the same voice.",
  );
  // The other host can take the voice that is free now.
  fireEvent.click(radio("host_b", LABELS.warm));
  expect(done.disabled).toBe(false);
});

test("the podcast pauses for a preview and goes on after it [M6.12]", async () => {
  await open();
  act(() => session.play());
  press("Play Calm, low, Host A");
  expect(session.read().playing).toBe(false);
  expect(said[0]?.files).toEqual(["/files/calm"]);
  expect(screen.getAllByText("Stop")).toHaveLength(1);
  // Another preview ends the first one, and the podcast still waits.
  press("Play Warm, steady, Host A");
  expect(said[0]?.stop).toHaveBeenCalled();
  expect(session.read().playing).toBe(false);
  act(() => said[1]?.end());
  expect(session.read().playing).toBe(true);
});

test("a preview while the podcast is paused leaves it paused [M6.12]", async () => {
  await open();
  press("Play Calm, low, Host A");
  act(() => said[0]?.end());
  expect(session.read().playing).toBe(false);
});

test("Play ends a preview, and closing the panel does too [M6.12]", async () => {
  await open();
  press("Play Calm, low, Host A");
  act(() => session.play());
  expect(said[0]?.stop).toHaveBeenCalled();
  press("Play Calm, low, Host A");
  cleanup();
  expect(said[1]?.stop).toHaveBeenCalled();
  expect(session.read().playing).toBe(true);
});

test("it counts the lines that are ready until all are [M6.12]", async () => {
  await open();
  expect(screen.queryByRole("progressbar")).toBeNull();
  fireEvent.click(radio("host_a", LABELS.calm));
  vi.useFakeTimers();
  press("Done");
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByText("New voices: 1 of 3 lines ready")).toBeDefined();
  server = inVoice("calm", 2, 2);
  await act(() => vi.advanceTimersByTimeAsync(2000));
  const bar = screen.getByRole("progressbar");
  expect(bar.getAttribute("aria-valuenow")).toBe("2");
  expect(screen.getByText("New voices: 2 of 3 lines ready")).toBeDefined();
  server = inVoice("calm", 2);
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(screen.queryByRole("progressbar")).toBeNull();
});

test("it says so if no voice is ready, or a choice is not saved [M6.12]", async () => {
  offered = [];
  render(<Panel />);
  await screen.findByText("The voices are being prepared. Try again later.");
  cleanup();
  offered = VOICES;
  works = false;
  await open();
  fireEvent.click(radio("host_a", LABELS.calm));
  press("Done");
  await screen.findByText("Your choice was not saved. Try again.");
  expect(onClose).not.toHaveBeenCalled();
});

test("a voice that is no longer offered is shown as the one in use [M6.12]", async () => {
  offered = VOICES.filter((voice) => voice.id !== "warm");
  await open();
  expect(radio("host_a", "The voice in use now").checked).toBe(true);
  fireEvent.click(radio("host_a", LABELS.calm));
  press("Done");
  await waitFor(() => expect(sent).toHaveLength(1));
});

test("lines that cannot be made end the progress, and Done tries again [M6.12]", async () => {
  vi.useFakeTimers();
  server = inVoice("warm", 1, 1);
  session = new Session(
    {
      playlist: async () => server,
      follow: () => () => {},
      saveProgress: async () => {},
    } as unknown as Api,
    new SilentSound(),
    server,
    "device",
  );
  render(<Panel />);
  await act(() => vi.advanceTimersByTimeAsync(300_000));
  expect(screen.queryByRole("progressbar")).toBeNull();
  screen.getByText(/2 of 3 lines are not in the new voice yet/);
  press("Done");
  await act(() => vi.advanceTimersByTimeAsync(10));
  expect(sent).toHaveLength(1);
});
