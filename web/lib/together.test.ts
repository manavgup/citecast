import { beforeEach, describe, expect, test, vi } from "vitest";

import type { Api } from "./api";
import { playlist, settle, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import type { Playlist, Position } from "./types";

// Two features at once, which a review found broken (ES-01 sections 3 to 6).
const Q = { id: "q", after: ["a", 1] as [string, number] };
let copy: Playlist;
let sound: SilentSound;
let session: Session;
const api = {
  playlist: vi.fn(),
  saveProgress: async () => {},
  follow: () => () => {},
};
const now = () => session.read();
const heard = () => now().timeline.lines[now().heard.index]?.key;
const start = (position: Position | null) => {
  sound = new SilentSound();
  session = new Session(
    api as unknown as Api,
    sound,
    copy,
    "device",
    position,
    new TestClock(),
  );
};
/** The file does not load. */
const fail = async () => {
  sound.playing = false;
  sound.onTrouble("load", true);
  await settle();
};
const inVoice = (segment: string, voice: string) => {
  const next = structuredClone(copy);
  // The chapters' files are in the old voices.
  for (const chapter of next.chapters) chapter.audio = null;
  for (const item of next.items)
    if (item.segment_version_id === segment && item.render)
      item.render = {
        ...item.render,
        voice,
        url: `/files/${segment}-${voice}?signature=1`,
      };
  return next;
};

beforeEach(() => {
  copy = playlist([Q]);
  api.playlist.mockReset();
  api.playlist.mockImplementation(async () => copy);
});

describe("a part that failed [M5.6] [M5.7]", () => {
  test("is forgotten in the original, so Skip cannot drop a good chapter", async () => {
    start({ segment_version_id: "q-answer", sentence_id: "s1", word: 0 });
    session.play();
    await fail();
    await fail();
    expect(now().problem).toBe("failed");
    session.hearOriginal(true);
    expect(now().problem).toBeNull();
    expect(heard()).toBe("a:s2");
  });

  test("is forgotten when the line gets a file in another voice", async () => {
    start({ segment_version_id: "a", sentence_id: "s1", word: 0 });
    session.play();
    await fail();
    await fail();
    expect(now().problem).toBe("failed");
    copy = inVoice("a", "calm");
    await session.refresh();
    expect(now().problem).toBeNull();
    expect(heard()).toBe("a:s1");
  });

  test("an address that runs out at the same place again is loaded again", async () => {
    start({ segment_version_id: "c", sentence_id: "s1", word: 0 });
    session.play();
    await fail();
    expect([sound.playing, now().problem]).toEqual([true, null]);
    sound.go(sound.heard.index, sound.heard.time + 1.5);
    session.skip(-1.5);
    api.playlist.mockClear();
    await fail();
    expect(api.playlist).toHaveBeenCalledOnce();
    expect([sound.playing, now().problem]).toEqual([true, null]);
  });
});

test("removing a late answer that plays stays silent if it was paused before [M5.4]", async () => {
  start({ segment_version_id: "c", sentence_id: "s1", word: 0 });
  session.playLate("q");
  expect(sound.playing).toBe(true);
  copy = playlist([], 2);
  await session.refresh();
  expect([heard(), sound.playing, now().playing]).toEqual([
    "c:s1",
    false,
    false,
  ]);
});

test("an older load that comes last does not undo new audio [M5.7]", async () => {
  start({ segment_version_id: "c", sentence_id: "s1", word: 0 });
  const old = copy;
  let answer = () => {};
  api.playlist.mockImplementationOnce(
    () => new Promise((resolve) => (answer = () => resolve(old))),
  );
  const first = session.refresh();
  copy = inVoice("c", "calm");
  await session.refresh();
  const file = now().timeline.lines.at(-1)?.file;
  answer();
  await first;
  expect(now().timeline.lines.at(-1)?.file).toBe(file);
  expect(file).toContain("calm");
});
