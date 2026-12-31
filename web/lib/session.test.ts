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
    sendClip: async () => "clip",
    clip: async () => ({ state: "heard", text: "What?" }),
    forgetClip: async () => {},
    question: async () => server.question,
    cancel: async () => ({ state: "cancelled" }),
    retry: async () => ({}),
    remove: async () => ({}),
    follow: (_branch, _seen, onChange) => {
      heard = onChange;
      return () => {};
    },
    progress: async () => ({ position: null, other_device: null }),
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

  test("asked while paused, the sentence is finished, the answer plays, and it pauses again", async () => {
    session.play();
    session.pause();
    void session.ask("What?");
    expect(kind()).toBe("checking");
    // It does not claim to have gone on, however long it takes.
    await clock.pass(PATIENCE_MS * 2);
    expect([kind(), sound.playing]).toEqual(["checking", false]);
    answer(mine);
    await clock.pass(400);
    expect(sound.playing).toBe(true);
    for (let n = 0; n < 6; n++) sound.finishLine();
    // Nothing is left out, not even the start of the sentence.
    expect(played()).toBe("a:s1 q-ack:s1 q-answer:s1 q-bridge:s1");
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

  test("a second question waits for the first, and keeps its own place", async () => {
    session.play();
    void session.ask("One?");
    void session.ask("Two?");
    expect(kind()).toBe("waiting");
    expect(api.ask).toHaveBeenCalledTimes(1);
    sound.finishLine();
    answer(mine);
    await clock.pass(400);
    expect(api.ask).toHaveBeenCalledTimes(2);
    expect(api.ask.mock.calls[1]?.[1]).toMatchObject({
      text: "Two?",
      anchor: { segment_version_id: "a", sentence_id: "s1" },
    });
    // Its answer is ahead, so it plays in its place without being offered.
    answer(mine, { id: "r", after: ["a", 1] });
    await clock.pass(400);
    expect(kind()).toBeUndefined();
    for (let n = 0; n < 7; n++) sound.finishLine();
    expect(played()).toBe(
      "a:s1 q-ack:s1 q-answer:s1 q-bridge:s1 r-ack:s1 r-answer:s1 r-bridge:s1 a:s2",
    );
  });

  describe("not covered", () => {
    let speech: { files: string[]; done: () => void; log: string[] };
    beforeEach(() => {
      session.say = (files, _rate, done) => {
        const log: string[] = [];
        speech = { files, done, log };
        return {
          pause: () => log.push("pause"),
          play: () => log.push("play"),
          stop: () => log.push("stop"),
        };
      };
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
      speech = { files: [], done: () => {}, log: [] };
    });

    test("it is said aloud after the sentence, and nothing is added", async () => {
      session.play();
      void session.ask("What?");
      await clock.pass(400);
      // Not before the sentence has ended.
      expect(speech.files).toEqual([]);
      sound.finishLine();
      await clock.pass(100);
      expect(speech.files).toEqual(["/files/a?signature=1"]);
      expect([kind(), sound.playing]).toEqual(["not_covered", false]);
      expect(session.read().playing).toBe(true);
      speech.done();
      expect(sound.playing).toBe(true);
      expect(session.read().timeline.added).toBe(0);
    });

    test("it can be paused and played, like anything else", async () => {
      session.play();
      void session.ask("What?");
      sound.finishLine();
      await clock.pass(400);
      session.toggle();
      expect([speech.log, session.read().playing]).toEqual([["pause"], false]);
      session.toggle();
      expect(speech.log).toEqual(["pause", "play"]);
      expect([sound.playing, session.read().playing]).toEqual([false, true]);
    });

    test("seeking ends it, playback goes on, and a waiting question is sent", async () => {
      session.play();
      void session.ask("One?");
      sound.finishLine();
      void session.ask("Two?");
      await clock.pass(400);
      session.seek(4);
      await settle();
      expect(speech.log).toEqual(["stop"]);
      expect(sound.playing).toBe(true);
      expect(api.ask.mock.calls[1]?.[1]).toMatchObject({ text: "Two?" });
    });

    test.each([
      ["seeking", () => session.seek(7)],
      ["pausing and playing", () => (session.pause(), session.play())],
    ])("%s before the sentence ends does not get stuck", async (_, act) => {
      session.play();
      void session.ask("One?");
      await clock.pass(400);
      act();
      await clock.pass(200);
      sound.finishLine();
      await clock.pass(200);
      if (speech.files.length) speech.done();
      expect(kind()).toBe("not_covered");
      void session.ask("Two?");
      await settle();
      expect(api.ask).toHaveBeenCalledTimes(2);
      expect(sound.playing).toBe(true);
    });
  });

  test("a new playlist before the sentence ends does not lose the place to stop", async () => {
    session.play();
    // Another tab changed the copy, so the question is sent again.
    api.ask.mockRejectedValueOnce(new ApiError(409, "stale_branch", {}));
    void session.ask("What?");
    server.playlist = playlist([], 4);
    await settle();
    expect(session.read().playlist.version).toBe(4);
    sound.finishLine();
    expect([kind(), sound.playing]).toEqual(["checking", false]);
    answer(mine);
    await clock.pass(400);
    sound.finishLine();
    expect(played()).toBe("a:s1 q-ack:s1");
  });

  test("one failed request after the answer is ready is tried again", async () => {
    session.play();
    void session.ask("What?");
    sound.finishLine();
    answer(mine);
    api.playlist.mockRejectedValueOnce(new ApiError(0, "offline", {}));
    await clock.pass(2000);
    sound.finishLine();
    expect(played()).toBe("a:s1 q-ack:s1");
  });

  test("while the server is down it asks less and less often", async () => {
    session.play();
    void session.ask("What?");
    api.question.mockRejectedValue(new ApiError(0, "offline", {}));
    await clock.pass(60_000);
    expect(api.question.mock.calls.length).toBeLessThan(18);
  });

  test("a follow-up to a late answer still ends where the listener was", async () => {
    server.playlist = playlist([mine], 2);
    const place = { segment_version_id: "b", sentence_id: "s2", word: 0 };
    session = new Session(api, sound, server.playlist, "device", place, clock);
    session.play();
    session.playLate("q");
    sound.finishLine();
    void session.ask("And then?");
    sound.finishLine();
    expect(kind()).toBe("checking");
    answer(mine, { id: "f", after: ["a", 1], parent: "q" });
    await clock.pass(400);
    for (let n = 0; n < 3; n++) sound.finishLine();
    expect(played()).toBe("q-ack:s1 q-answer:s1 f-ack:s1 f-answer:s1 b:s2");
  });

  test("a late answer played while paused leaves it paused", async () => {
    server.playlist = playlist([mine], 2);
    const place = { segment_version_id: "b", sentence_id: "s2", word: 1 };
    session = new Session(api, sound, server.playlist, "device", place, clock);
    session.playLate("q");
    for (let n = 0; n < 4; n++) sound.finishLine();
    const { timeline, heard, playing } = session.read();
    expect(timeline.lines[heard.index]?.key).toBe("b:s2");
    expect(playing).toBe(false);
  });

  test("a question from before the page was closed is still followed [T-PLY-06]", async () => {
    const waiting = {
      ...playlist([], 1),
      questions: [question("q", "preparing")],
    };
    session = new Session(api, sound, waiting, "device", null, clock);
    expect(kind()).toBe("later");
    session.play();
    sound.finishLine();
    sound.finishLine();
    answer(mine);
    await clock.pass(400);
    expect(kind()).toBe("ready");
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
    expect(session.read().notice).toMatchObject({
      kind: "failed",
      text: "What?",
      question: null,
    });
    sound.finishLine();
    expect(sound.playing).toBe(true);
    // Sent again as the same request, in case the first one did arrive.
    api.ask.mockResolvedValue("q");
    await session.retry(null, "What?");
    const ids = api.ask.mock.calls.map((call) => call[1].request_id);
    expect(new Set(ids).size).toBe(1);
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

  test("resume is offered at the last saved word, at most 10 seconds behind [PLY-006] [M6.2]", async () => {
    session.play();
    await clock.pass(9_000);
    expect(api.saveProgress).not.toHaveBeenCalled();
    await clock.pass(1_000);
    expect(api.saveProgress).toHaveBeenCalledTimes(1);
    const saved = api.saveProgress.mock.calls[0]?.[1] as {
      position: {
        segment_version_id: string;
        sentence_id: string;
        word: number;
      };
    };
    session.close();
    sound = new SilentSound();
    session = new Session(
      api,
      sound,
      server.playlist,
      "device",
      saved.position,
      clock,
    );
    const { heard, playing } = session.read();
    expect(playing).toBe(false);
    expect(session.read().timeline.lines[heard.index]?.sentence).toBe(
      saved.position.sentence_id,
    );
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
    sound.onTrouble("load", true);
    await settle();
    expect(api.playlist).toHaveBeenCalledTimes(1);
    expect(sound.playing).toBe(true);
    sound.playing = false;
    sound.onTrouble("load", true);
    await settle();
    expect(session.read()).toMatchObject({ problem: "failed", playing: false });
  });

  test("a file that fails while paused does not start to play", async () => {
    sound.onTrouble("load", false);
    await settle();
    expect(api.playlist).toHaveBeenCalledTimes(1);
    expect([sound.playing, kind()]).toEqual([false, undefined]);
  });
});

describe("answers from the documents", () => {
  const later = { segment_version_id: "c", sentence_id: "s1", chapter: 2 };
  const talk = async () => {
    const from = session.talk();
    if (!from) throw new Error("There is nothing to talk about.");
    await session.ask("What?", from);
  };

  test("talking is silent at once, and the answer comes before the sentence, which plays again [M9.7]", async () => {
    session.play();
    sound.finishLine();
    const from = session.talk();
    expect(sound.playing).toBe(false);
    expect(from).toEqual({
      anchor: { segment_version_id: "a", sentence_id: "s2", word: 0 },
      playing: true,
    });
    if (from) void session.ask("What?", from);
    expect(kind()).toBe("checking");
    expect(api.ask.mock.calls[0]?.[1]).toMatchObject({ input: "voice" });
    answer(mine);
    await clock.pass(400);
    for (let n = 0; n < 4; n++) sound.finishLine();
    expect(played()).toBe("a:s1 q-ack:s1 q-answer:s1 q-bridge:s1 a:s2");
  });

  test.each(
    (["typed", "spoken"] as const).flatMap((how) =>
      ([0, 0.5, 0.99] as const).map((time) => [how, time] as const),
    ),
  )(
    "a %s question %f s into a sentence: what is heard, and where it goes on [T-PLY-08] [PLY-008] [PLY-010]",
    async (how, time) => {
      const typed = how === "typed";
      const line = session.read().timeline.lines[1]!;
      session.play();
      sound.go(1, line.start + time);
      const word = session.read().heard.word;
      if (typed) void session.ask("What?");
      else await talk();
      expect(api.ask.mock.calls[0]?.[1]).toMatchObject({
        anchor: { segment_version_id: "a", sentence_id: "s2", word },
      });
      // Typed: the sentence is finished first. Spoken: silent at once, and it plays again.
      expect(sound.playing).toBe(typed);
      if (typed) sound.finishLine();
      answer({ id: "q", after: ["a", typed ? 2 : 1] });
      await clock.pass(400);
      for (let n = 0; n < 4; n++) sound.finishLine();
      const asked = "q-ack:s1 q-answer:s1 q-bridge:s1";
      expect(played()).toBe(typed ? `a:s2 ${asked} a:s3` : `${asked} a:s2`);
    },
  );

  test("talking while paused: the answer plays, and it is paused again [M9.7]", async () => {
    session.play();
    sound.finishLine();
    session.pause();
    await talk();
    answer(mine);
    await clock.pass(400);
    for (let n = 0; n < 3; n++) sound.finishLine();
    expect(sound.playing).toBe(false);
    expect(played()).toBe("a:s1 q-ack:s1 q-answer:s1 q-bridge:s1");
  });

  test("talk while an earlier question is looked for: it is not a pause [M9.7]", async () => {
    session.play();
    void session.ask("One?");
    sound.finishLine();
    expect([kind(), sound.playing]).toEqual(["checking", false]);
    const from = session.talk();
    expect(from?.playing).toBe(true);
    if (from) session.talked(from);
    expect(sound.playing).toBe(true);
  });

  test("played on while it was written down: the answer is offered, and the place is kept [M9.7]", async () => {
    session.play();
    const from = session.talk();
    if (!from) throw new Error("There is nothing to talk about.");
    session.play();
    for (let n = 0; n < 4; n++) sound.finishLine();
    const here = session.read().heard.index;
    void session.ask("What?", from);
    expect(api.ask.mock.calls[0]?.[1]).toMatchObject({ anchor: from.anchor });
    expect([sound.playing, session.read().heard.index]).toEqual([true, here]);
    const key = session.read().timeline.lines[here]?.key;
    answer({ id: "q", after: ["a", 0] });
    await clock.pass(400);
    const { heard, timeline } = session.read();
    expect(timeline.lines[heard.index]?.key).toBe(key);
    expect(kind()).toBe("ready");
  });

  test("a spoken follow-up inside a paused late answer: it stays paused after it [M9.7]", async () => {
    session.play();
    void session.ask("One?");
    sound.finishLine();
    await clock.pass(PATIENCE_MS + 100);
    answer(mine);
    await clock.pass(400);
    session.playLate("q");
    session.pause();
    server.question = question("r", "preparing");
    await talk();
    answer(mine, { id: "r", after: ["a", 1], parent: "q" });
    await clock.pass(400);
    for (let n = 0; n < 6; n++) sound.finishLine();
    expect(sound.playing).toBe(false);
  });

  test("a spoken question that takes too long lets the podcast go on [M9.7]", async () => {
    session.play();
    await talk();
    await clock.pass(PATIENCE_MS + 100);
    expect([kind(), sound.playing]).toEqual(["later", true]);
  });

  test("nothing was asked after all, so it plays on [M9.7]", () => {
    session.play();
    const from = session.talk();
    if (from) session.talked(from);
    expect(sound.playing).toBe(true);
    session.pause();
    const paused = session.talk();
    if (paused) session.talked(paused);
    expect(sound.playing).toBe(false);
  });

  test("covered later: a jump to the first line about it, and back to the same word [M9.12] [T-ASK-07]", async () => {
    session.play();
    void session.ask("What?");
    sound.finishLine();
    answer(mine);
    server.question = {
      ...server.question,
      result: { later, partly: true, missing: "who?" },
    };
    await clock.pass(400);
    expect(session.read().notice).toMatchObject({
      kind: "part",
      missing: "who?",
    });
    session.dismiss();
    expect(kind()).toBe("more");
    for (let n = 0; n < 3; n++) sound.finishLine();
    session.goToWord(session.read().heard.index, 1);
    session.jump(later);
    const lines = session.read().timeline.lines;
    const here = () => lines[session.read().heard.index]?.key;
    expect(lines[session.read().heard.index]?.segment).toBe("c");
    expect([kind(), sound.playing]).toEqual(["back", true]);
    const notice = session.read().notice;
    if (notice?.kind === "back") session.goBack(notice.place);
    expect([here(), session.read().heard.word]).toEqual([lines[4]?.key, 1]);
    expect(kind()).toBeUndefined();
  });

  test("it says when the answer is being checked [M9.5]", async () => {
    session.play();
    void session.ask("What?");
    sound.finishLine();
    server.question = {
      ...question("q", "preparing"),
      step: "checking",
    };
    await clock.pass(400);
    expect(session.read().notice).toMatchObject({ step: "checking" });
  });

  test("switched off meanwhile: the question is kept, and the copy is loaded again [M9.16]", async () => {
    api.ask.mockRejectedValueOnce(new ApiError(409, "questions_off", {}));
    server.playlist = { ...server.playlist, asking: "off" };
    await session.ask("What?");
    expect(session.read().notice).toMatchObject({ code: "questions_off" });
    await clock.pass(10);
    expect(session.read().playlist.asking).toBe("off");
  });
});

test("a look that finds nothing new leaves the page as it is [M6.18]", async () => {
  const before = session.read().timeline;
  server.playlist = JSON.parse(
    JSON.stringify(playlist()).replaceAll("signature=1", "signature=2"),
  ) as Playlist;
  await session.look();
  expect(session.read().timeline).toBe(before);
  server.playlist.newer_version_id = "v2";
  await session.look();
  expect(session.read().newerOffer).toBe("v2");
});
