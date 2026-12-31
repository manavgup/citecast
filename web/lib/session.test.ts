import { beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError } from "./api";
import {
  playlist,
  question,
  settle,
  SilentSound,
  TestClock,
  type Fake,
} from "./samples";
import { PATIENCE_MS, Session } from "./session";
import type { Playlist, Question } from "./types";

let sound: SilentSound;
let clock: TestClock;
let server: { playlist: Playlist; question: Question };
let api: { [K in keyof Fake]: ReturnType<typeof vi.fn> & Fake[K] };
let session: Session;
let heard: (version: number) => void;

const kind = () => session.read().notice?.kind;
const played = () => sound.played.join(" ");
const mine = { id: "q", after: ["a", 1] as [string, number] };

/** The worker finishes, and the answer is in the listener's copy. */
const answer = (...asked: Parameters<typeof playlist>[0] & object) => {
  server.playlist = playlist(asked, server.playlist.version + 1);
  server.question = question(asked.at(-1)?.id ?? "", "inserted");
};

beforeEach(() => {
  sound = new SilentSound();
  clock = new TestClock();
  server = { playlist: playlist(), question: question("q", "preparing") };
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
    follow: (_branch, _seen, onChange) => {
      heard = onChange;
      return () => {};
    },
    progress: async () => null,
    saveProgress: async () => {},
  };
  api = Object.fromEntries(
    Object.entries(fake).map(([name, run]) => [name, vi.fn(run as never)]),
  ) as never;
  session = new Session(api, sound, server.playlist, "device", null, clock);
});

describe("asking while it plays [M5.4]", () => {
  test("the sentence is finished, then the answer plays, then the script goes on", async () => {
    session.play();
    void session.ask(" What? ");
    expect(kind()).toBe("next");
    expect(api.ask.mock.calls[0]?.[1]).toMatchObject({
      text: "What?",
      branch_version: 1,
      anchor: { segment_version_id: "a", sentence_id: "s1", word: 0 },
    });
    sound.finishLine();
    expect([kind(), sound.playing]).toEqual(["checking", false]);
    answer(mine);
    await clock.pass(400);
    expect([kind(), sound.playing]).toEqual([undefined, true]);
    for (let n = 0; n < 4; n++) sound.finishLine();
    expect(played()).toBe("a:s1 q-ack:s1 q-answer:s1 q-bridge:s1 a:s2");
  });

  test("an answer that is ready before the sentence ends follows it without a stop", async () => {
    session.play();
    void session.ask("What?");
    answer(mine);
    await clock.pass(400);
    expect([kind(), sound.playing]).toEqual([undefined, true]);
    sound.finishLine();
    sound.finishLine();
    expect(played()).toBe("a:s1 q-ack:s1");
    expect(sound.playing).toBe(true);
  });

  test("after 8 seconds the podcast goes on, and the answer is offered, not played", async () => {
    session.play();
    void session.ask("What?");
    sound.finishLine();
    await clock.pass(PATIENCE_MS - 100);
    expect(sound.playing).toBe(false);
    await clock.pass(200);
    expect([kind(), sound.playing]).toEqual(["later", true]);
    sound.finishLine();
    answer(mine);
    await clock.pass(400);
    expect(kind()).toBe("ready");
    sound.finishLine();
    expect(played()).toBe("a:s1 a:s2 a:s3");

    // Played on request, without its bridge, and then back to the same place.
    session.playLate("q");
    sound.finishLine();
    sound.finishLine();
    sound.finishLine();
    expect(played()).toBe("a:s1 a:s2 a:s3 q-ack:s1 q-answer:s1 b:s1");
  });

  test("seeking while it is being prepared makes it a late answer", async () => {
    session.play();
    void session.ask("What?");
    sound.finishLine();
    session.seek(7.5);
    session.play();
    expect([kind(), sound.playing]).toEqual(["later", true]);
    answer(mine);
    await clock.pass(400);
    expect(kind()).toBe("ready");
    const { timeline, heard } = session.read();
    expect(timeline.lines[heard.index]?.key).toBe("c:s2");
  });

  test("asked while paused, the answer plays and then it pauses again", async () => {
    void session.ask("What?");
    expect(kind()).toBe("checking");
    answer(mine);
    await clock.pass(400);
    expect(sound.playing).toBe(true);
    for (let n = 0; n < 5; n++) sound.finishLine();
    expect(played()).toBe("q-ack:s1 q-answer:s1 q-bridge:s1");
    expect(session.read().playing).toBe(false);
  });

  test("a follow-up lets the rest of the answer play first", async () => {
    server.playlist = playlist([mine], 2);
    session = new Session(api, sound, server.playlist, "device", null, clock);
    session.play();
    sound.finishLine();
    void session.ask("And then?");
    sound.finishLine();
    expect(sound.playing).toBe(true);
    sound.finishLine();
    expect([kind(), played()]).toEqual([
      "checking",
      "a:s1 q-ack:s1 q-answer:s1",
    ]);
    answer(mine, { id: "f", after: ["a", 1], parent: "q" });
    await clock.pass(400);
    for (let n = 0; n < 4; n++) sound.finishLine();
    expect(sound.played.slice(3)).toEqual([
      "f-ack:s1",
      "f-answer:s1",
      "q-bridge:s1",
      "a:s2",
    ]);
  });

  test("a second question waits for the first", async () => {
    session.play();
    void session.ask("One?");
    void session.ask("Two?");
    expect(kind()).toBe("waiting");
    expect(api.ask).toHaveBeenCalledTimes(1);
    answer(mine);
    await clock.pass(400);
    expect(api.ask).toHaveBeenCalledTimes(2);
    expect(api.ask.mock.calls[1]?.[1]).toMatchObject({ text: "Two?" });
  });

  test("not covered is said aloud, and nothing is added", async () => {
    const files: string[][] = [];
    let done = () => {};
    session.playFiles = (list, _rate, finished) => {
      files.push(list);
      done = finished;
      return () => {};
    };
    session.play();
    void session.ask("What?");
    server.question = {
      ...question("q", "not_covered", { text: "They do not say." }),
      say: [
        {
          speaker_id: "host_a",
          text: "They do not say.",
          render: playlist().items[0]?.render ?? null,
        },
      ],
    };
    await clock.pass(400);
    // Not before the sentence has ended.
    expect(files).toEqual([]);
    sound.finishLine();
    await clock.pass(100);
    expect(files).toEqual([["/files/a?signature=1"]]);
    expect([kind(), sound.playing]).toEqual(["not_covered", false]);
    done();
    expect(sound.playing).toBe(true);
    expect(session.read().timeline.added).toBe(0);
  });

  test.each(["text_only", "failed"] as const)(
    "%s shows its message, and the podcast goes on",
    async (state) => {
      session.play();
      void session.ask("What?");
      server.question = question("q", state, { text: "Two people." });
      await clock.pass(400);
      sound.finishLine();
      await clock.pass(100);
      expect([kind(), sound.playing]).toEqual([state, true]);
      answer(mine);
      await session.retry("q", "What?");
      await clock.pass(400);
      expect(kind()).toBe("ready");
    },
  );
});

describe("cancel, sending again and removing [M5.4]", () => {
  test("cancel goes on with the script", async () => {
    session.play();
    void session.ask("What?");
    sound.finishLine();
    await settle();
    await session.cancel();
    expect(api.cancel).toHaveBeenCalledWith("q");
    expect([kind(), sound.playing]).toEqual([undefined, true]);
    sound.finishLine();
    expect(played()).toBe("a:s1 a:s2");
  });

  test("a cancel that comes too late shows the answer that is there", async () => {
    session.play();
    void session.ask("What?");
    await settle();
    answer(mine);
    api.cancel.mockResolvedValue({ state: "inserted" });
    await session.cancel();
    expect(session.read().timeline.added).toBeGreaterThan(0);
  });

  test("an old version is loaded again and sent with the same request ID", async () => {
    api.ask.mockRejectedValueOnce(new ApiError(409, "stale_branch", {}));
    server.playlist = playlist([], 5);
    void session.ask("What?");
    await settle();
    const sent = api.ask.mock.calls.map((call) => call[1]);
    expect(sent).toMatchObject([{ branch_version: 1 }, { branch_version: 5 }]);
    expect(new Set(sent.map((body) => body.request_id)).size).toBe(1);
  });

  test("when it cannot be sent, the text is kept and the podcast goes on", async () => {
    session.play();
    api.ask.mockRejectedValue(new ApiError(0, "offline", {}));
    void session.ask("What?");
    await settle();
    expect(session.read().notice).toEqual({
      kind: "failed",
      text: "What?",
      question: null,
    });
    sound.finishLine();
    expect(sound.playing).toBe(true);
  });

  test("removing the answer that plays moves to the script after it", async () => {
    server.playlist = playlist([mine], 2);
    session = new Session(api, sound, server.playlist, "device", null, clock);
    session.play();
    sound.finishLine();
    server.playlist = playlist([], 3);
    await session.remove("q");
    expect(api.remove).toHaveBeenCalledWith("q", 2, false);
    sound.finishLine();
    expect(played()).toBe("a:s1 a:s2");
  });

  test("follow-ups are counted before anything is removed", async () => {
    const refusal = new ApiError(409, "has_followups", { count: 2 });
    api.remove.mockRejectedValueOnce(refusal);
    await session.remove("q");
    expect(session.read().notice).toEqual({
      kind: "remove",
      question: "q",
      followups: 2,
    });
    await session.remove("q", true);
    expect(api.remove).toHaveBeenLastCalledWith("q", 1, true);
    expect(kind()).toBeUndefined();
  });
});

describe("a change on another device [M3.10]", () => {
  test("it is loaded, and playback goes on in the same sentence", async () => {
    session.play();
    sound.finishLine();
    server.playlist = playlist([mine], 2);
    heard(2);
    await settle();
    expect(session.read().playlist.version).toBe(2);
    sound.finishLine();
    expect(played()).toBe("a:s1 a:s2");
  });

  test("a version it already has is not loaded again", async () => {
    heard(1);
    await settle();
    expect(api.playlist).not.toHaveBeenCalled();
  });

  test("if loading fails, playback goes on", async () => {
    session.play();
    api.playlist.mockRejectedValue(new ApiError(0, "offline", {}));
    heard(2);
    await settle();
    sound.finishLine();
    expect([kind(), sound.playing]).toEqual([undefined, true]);
  });
});

describe("the listener's place [M3.12]", () => {
  test("it starts where this listener stopped, without playing", () => {
    const place = { segment_version_id: "b", sentence_id: "s2", word: 1 };
    session = new Session(api, sound, server.playlist, "device", place, clock);
    const { timeline, heard, playing } = session.read();
    expect(timeline.lines[heard.index]?.key).toBe("b:s2");
    expect(playing).toBe(false);
  });

  test("it is saved every 10 seconds, and on pause", async () => {
    session.play();
    await clock.pass(21_000);
    expect(api.saveProgress).toHaveBeenCalledTimes(2);
    session.pause();
    expect(api.saveProgress).toHaveBeenCalledTimes(3);
    await clock.pass(21_000);
    expect(api.saveProgress).toHaveBeenCalledTimes(3);
  });

  test("a file that fails is tried once more with new addresses", async () => {
    session.play();
    sound.onTrouble("load");
    await settle();
    expect(api.playlist).toHaveBeenCalledTimes(1);
    expect(sound.playing).toBe(true);
    sound.onTrouble("load");
    await settle();
    expect(kind()).toBe("trouble");
  });
});
