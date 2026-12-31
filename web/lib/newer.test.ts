import { beforeEach, describe, expect, test, vi } from "vitest";

import {
  playlist,
  question,
  settle,
  SilentSound,
  TestClock,
  type Fake,
} from "./samples";
import { Session } from "./session";
import type { Playlist, Question } from "./types";

const TWO = [
  { id: "q", after: ["a", 1] as [string, number] },
  { id: "r", after: ["b", 2] as [string, number] },
];

let sound: SilentSound;
let clock: TestClock;
let server: { playlist: Playlist; question: Question };
let api: { [K in keyof Fake]: ReturnType<typeof vi.fn> & Fake[K] };
let session: Session;

beforeEach(() => {
  sound = new SilentSound();
  clock = new TestClock();
  server = { playlist: playlist(TWO), question: question("q", "inserted") };
  const fake: Fake = {
    signIn: async () => {},
    signOut: async () => {},
    me: async () => ({ name: "ana" }),
    episodes: async () => [],
    open: async () => "branch",
    playlist: async () => server.playlist,
    ask: async () => server.question.question_id,
    question: async () => server.question,
    cancel: async () => ({ state: "cancelled" }),
    retry: async () => ({}),
    remove: async () => ({}),
    follow: () => () => {},
    progress: async () => null,
    saveProgress: async () => {},
  } as unknown as Fake;
  api = Object.fromEntries(
    Object.entries(fake).map(([name, run]) => [name, vi.fn(run as never)]),
  ) as never;
  session = new Session(api, sound, server.playlist, "device", null, clock);
});

describe("offer a new version once [T-PLY-19] [PLY-021] [M6.18]", () => {
  test("publishing version 2 leaves a copy with two questions unchanged and offers the new version once", async () => {
    const before = session.read().playlist;
    expect(before.questions.map((q) => q.question_id)).toEqual(["q", "r"]);
    expect(session.read().newerOffer).toBeNull();

    // Version 2 is published. The copy itself does not change (BRN-016, D19).
    server.playlist = {
      ...playlist(TWO, before.version),
      newer_version_id: "version-2",
    };
    await session.look();
    await settle();

    const after = session.read().playlist;
    expect(after.items.map((item) => item.id)).toEqual(
      before.items.map((item) => item.id),
    );
    expect(after.questions.map((q) => q.question_id)).toEqual(["q", "r"]);
    expect(after.newer_version_id).toBe("version-2");
    expect(session.read().newerOffer).toBe("version-2");

    // The same newer version is not offered as a fresh appearance.
    await session.look();
    expect(session.read().newerOffer).toBe("version-2");

    session.keepCopy();
    expect(session.read().newerOffer).toBeNull();
    await session.look();
    expect(session.read().newerOffer).toBeNull();
    expect(session.read().playlist.questions).toHaveLength(2);
  });

  test("a copy opened after version 2 is published is offered the new version once", () => {
    server.playlist = { ...playlist(TWO), newer_version_id: "version-2" };
    session = new Session(api, sound, server.playlist, "device", null, clock);
    expect(session.read().newerOffer).toBe("version-2");
    expect(session.read().playlist.questions).toHaveLength(2);
    session.keepCopy();
    expect(session.read().newerOffer).toBeNull();
  });

  test("keeping the copy does not change playback or the questions", async () => {
    session.play();
    sound.finishLine();
    const place = session.read().heard;
    server.playlist = {
      ...playlist(TWO, 1),
      newer_version_id: "version-2",
    };
    await session.look();
    session.keepCopy();
    expect(session.read().playing).toBe(true);
    expect(session.read().heard).toEqual(place);
    expect(session.read().playlist.questions).toHaveLength(2);
  });
});
