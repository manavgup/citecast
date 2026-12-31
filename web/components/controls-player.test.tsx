import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useSyncExternalStore } from "react";
import { afterEach, describe, expect, test } from "vitest";

import type { Api } from "@/lib/api";
import { playlist, SilentSound, TestClock } from "@/lib/samples";
import { Session } from "@/lib/session";
import { buildTimeline, shownLength } from "@/lib/timeline";

import { usePlayerKeys } from "./player-keys";
import { Transport } from "./transport";

afterEach(cleanup);

const css = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), "../app/globals.css"),
  "utf8",
);

function open(asked: Parameters<typeof playlist>[0] = []) {
  const sound = new SilentSound();
  const clock = new TestClock();
  const copy = playlist(asked);
  const api = {
    playlist: async () => copy,
    follow: () => () => {},
    saveProgress: async () => {},
  } as unknown as Api;
  const session = new Session(api, sound, copy, "device", null, clock);
  return { session, sound };
}

function Player({ session }: { session: Session }) {
  const now = useSyncExternalStore(
    session.subscribe,
    session.read,
    session.read,
  );
  usePlayerKeys(session);
  return (
    <>
      <Transport session={session} now={now} />
      <label>
        Your question
        <input name="question" />
      </label>
    </>
  );
}

describe("play controls, time and speed [PLY-001] [PLY-004] [M6.3]", () => {
  test("play, skip and speed use the shared controls and work by keyboard", async () => {
    const user = userEvent.setup();
    const { session } = open();
    render(<Player session={session} />);

    const play = screen.getByRole("button", { name: "Play" });
    expect(play.className).toContain("icon-button");
    expect(screen.getByRole("button", { name: /Back 15/ }).className).toMatch(
      /\bplain\b/,
    );
    expect(
      screen.getByRole("button", { name: /Forward 15/ }).className,
    ).toMatch(/\bplain\b/);
    expect(screen.getByRole("button", { name: /Speed 1x/ }).className).toMatch(
      /\bbutton\b/,
    );

    play.focus();
    await user.keyboard("{Enter}");
    expect(session.read().playing).toBe(true);
    expect(screen.getByRole("button", { name: "Pause" })).toBeDefined();

    await user.keyboard(" ");
    expect(session.read().playing).toBe(false);

    const before = session.time();
    await user.keyboard("{ArrowRight}");
    // The sample is shorter than 15 seconds, so a skip lands at the end.
    expect(session.time()).toBeGreaterThan(before + 5);
    await user.keyboard("{ArrowLeft}");
    expect(session.time()).toBeLessThan(1);

    await user.keyboard("{ArrowUp}");
    expect(session.read().rate).toBe(1.25);
    await user.keyboard("{ArrowDown}");
    expect(session.read().rate).toBe(1);

    // On another button, Space presses that button and does not start the podcast.
    screen.getByRole("button", { name: /Speed 1x/ }).focus();
    await user.keyboard(" ");
    expect(session.read()).toMatchObject({ rate: 1.25, playing: false });
  });

  test("skip and speed buttons change the place and the rate", async () => {
    const user = userEvent.setup();
    const { session } = open();
    render(<Player session={session} />);

    await user.click(screen.getByRole("button", { name: /Forward 15/ }));
    expect(session.time()).toBeGreaterThan(7);

    await user.click(screen.getByRole("button", { name: /Speed 1x/ }));
    expect(session.read().rate).toBe(1.25);
    expect(screen.getByRole("button", { name: /Speed 1.25x/ })).toBeDefined();
  });

  test("shortcuts do nothing while the listener is typing", async () => {
    const user = userEvent.setup();
    const { session } = open();
    render(<Player session={session} />);

    await user.click(screen.getByLabelText("Your question"));
    await user.keyboard(" ");
    expect(session.read().playing).toBe(false);
    await user.keyboard("{ArrowRight}");
    expect(session.time()).toBe(0);
    await user.keyboard("{ArrowUp}");
    expect(session.read().rate).toBe(1);
  });

  test("with no questions the length is the original; with questions both parts show", () => {
    const plain = open();
    const { rerender } = render(<Player session={plain.session} />);
    const original = shownLength(
      plain.session.read().timeline.original,
      plain.session.read().timeline.added,
    );
    expect(original).toBe("0:08");
    expect(screen.getByText(original)).toBeDefined();
    expect(screen.queryByText(/\+/)).toBeNull();

    const asked = open([{ id: "q", after: ["a", 1] }]);
    rerender(<Player session={asked.session} />);
    const { original: script, added, total } = asked.session.read().timeline;
    expect(added).toBeGreaterThan(0.5);
    const shown = shownLength(script, added);
    expect(shown).toBe(
      `${shownLength(total, 0)} (${shownLength(script, 0)} + ${shownLength(added, 0)})`,
    );
    expect(screen.getByText(shownLength(total, 0))).toBeDefined();
    expect(
      screen.getByText(
        `(${shownLength(script, 0)} + ${shownLength(added, 0)})`,
      ),
    ).toBeDefined();
  });

  test("the original length and the added time stay visible on a narrow screen", () => {
    const phone = css.split("@media (max-width: 760px)").slice(1).join("");
    expect(phone).toMatch(
      /\.controls \.added \{\s*display:\s*(?:inline|block)/,
    );
    expect(phone).not.toMatch(/\.controls \.added,\s*\.controls \.label/);
    const asked = buildTimeline(playlist([{ id: "q", after: ["a", 1] }]));
    expect(shownLength(asked.original, asked.added)).toMatch(
      /^\d+:\d{2} \(\d+:\d{2} \+ \d+:\d{2}\)$/,
    );
  });
});
