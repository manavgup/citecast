import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import type { Api } from "./api";
import { playlist, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import type { Playlist } from "./types";
import { linesReady, saveVoices } from "./voices";

/** The copy in another voice, for the lines that are ready. Each voice has its own speed. */
function inVoice(copy: Playlist, voice: string, ready = "abcq"): Playlist {
  const speed = 1 + voice.length / 10;
  const items = copy.items.map((item) => {
    if (!item.render || !ready.includes(item.segment_version_id[0] ?? ""))
      return item;
    const sentences = item.render.sentences.map((sentence) => ({
      ...sentence,
      start_ms: sentence.start_ms * speed,
      words: sentence.words.map(([from, to]): [number, number] => [
        from * speed,
        to * speed,
      ]),
    }));
    const render = {
      ...item.render,
      voice,
      url: `/files/${item.segment_version_id}-${voice}?signature=1`,
      duration_ms: item.render.duration_ms * speed,
      sentences,
    };
    return { ...item, render };
  });
  // The chapter's file is in the old voices.
  const chapters = copy.chapters.map((one) => ({ ...one, audio: null }));
  return { ...copy, voices: { host_a: voice }, items, chapters };
}

let sound: SilentSound;
let clock: TestClock;
let server: Playlist;
let session: Session;

const here = () => {
  const { heard, timeline } = session.read();
  const line = timeline.lines[heard.index];
  return `${line?.key} ${heard.word} ${line?.file}`;
};
const load = async (copy: Playlist) => {
  server = copy;
  await session.refresh();
};

beforeEach(() => {
  sound = new SilentSound();
  clock = new TestClock();
  server = playlist();
  const api = {
    playlist: async () => server,
    follow: () => () => {},
    saveProgress: async () => {},
  } as unknown as Api;
  session = new Session(api, sound, server, "device", null, clock);
});
afterEach(() => vi.unstubAllGlobals());

describe("a change of voice [M5.7]", () => {
  test("the part that plays finishes in the old voice, and the next one is new", async () => {
    session.play();
    session.goToWord(0, 1);
    await load(inVoice(playlist([], 2), "calm"));
    // Nothing moved, in the middle of a sentence.
    expect([here(), sound.heard.time]).toEqual(["a:s1 1 /files/one", 0.5]);
    sound.finishLine();
    sound.finishLine();
    expect(here()).toBe("a:s3 0 /files/one");
    sound.finishLine();
    expect([here(), sound.playing]).toEqual(["b:s1 0 /files/b-calm", true]);
    // What was heard in the old voice is in the new one if the listener goes back.
    await clock.pass(1);
    session.goToWord(0, 1);
    expect(here()).toBe("a:s1 1 /files/a-calm");
  });

  test("a part that is not ready plays in the old voice", async () => {
    session.play();
    await load(inVoice(playlist([], 2), "calm", "c"));
    for (let n = 0; n < 3; n++) sound.finishLine();
    expect(here()).toBe("b:s1 0 /files/b");
    await load(inVoice(playlist([], 2), "calm", "bc"));
    for (let n = 0; n < 2; n++) sound.finishLine();
    expect(here()).toBe("b:s3 0 /files/b");
    sound.finishLine();
    expect([here(), sound.playing]).toEqual(["c:s1 0 /files/c-calm", true]);
  });

  test("paused, it goes on at the same word in the new voice", async () => {
    session.goToWord(1, 1);
    await load(inVoice(playlist([], 2), "calm"));
    expect(here()).toBe("a:s2 1 /files/a-calm");
    expect(sound.heard.time).toBeCloseTo(1.5 * 1.4);
  });

  test("pausing in the old voice, and playing again in the new one", async () => {
    session.play();
    session.goToWord(1, 1);
    await load(inVoice(playlist([], 2), "calm"));
    expect(here()).toBe("a:s2 1 /files/one");
    session.pause();
    await clock.pass(1);
    expect(here()).toBe("a:s2 1 /files/a-calm");
  });

  test("a question asked meanwhile still stops after the sentence", async () => {
    const answered = [{ id: "q", after: ["a", 1] as [string, number] }];
    const api = session["api"] as unknown as Record<string, unknown>;
    api.ask = async () => "q";
    api.question = async () => ({ question_id: "q", state: "preparing" });
    session.play();
    void session.ask("What?");
    await load(inVoice(playlist([], 2), "calm"));
    sound.finishLine();
    await clock.pass(10);
    expect(sound.playing).toBe(false);
    expect(session.read().notice?.kind).toBe("checking");
    server = inVoice(playlist(answered, 3), "calm");
    api.question = async () => ({
      question_id: "q",
      state: "inserted",
      result: {},
    });
    await clock.pass(1000);
    expect([here(), sound.playing]).toEqual([
      "q-ack:s1 0 /files/q-ack-calm",
      true,
    ]);
  });

  test("the totals are right while a part finishes in the old voice", async () => {
    session.play();
    await load(inVoice(playlist([], 2), "calm"));
    const { lines, total, original } = session.read().timeline;
    const sum = lines.reduce((all, line) => all + line.end - line.start, 0);
    expect(total).toBeCloseTo(sum);
    expect(original).toBeCloseTo(sum);
    // 3 s and the breath in the old file, and 5 s at the new speed.
    expect(sum).toBeCloseTo(3.12 + 5 * 1.4);
  });

  test("the place is kept after 20 changes, paused and playing", async () => {
    const voices = ["calm", "clear", "bright"];
    const places = session.read().timeline.lines.length;
    for (const playing of [false, true]) {
      for (let index = 0; index < places; index++) {
        session.goToWord(index, 1);
        const { key } = session.read().timeline.lines[index] ?? {};
        for (let n = 0; n < 20; n++) {
          if (playing) session.play();
          const before = here();
          const version = server.version + 1;
          await load(inVoice(playlist([], version), voices[n % 3] ?? ""));
          await clock.pass(1);
          const file = `/files/${key?.split(":")[0]}-${voices[n % 3]}`;
          expect(here()).toBe(playing ? before : `${key} 1 ${file}`);
          if (playing) session.pause();
          await clock.pass(1);
          expect(here()).toBe(`${key} 1 ${file}`);
        }
      }
    }
  });
});

describe("saving voices [M6.12]", () => {
  test("a copy that changed elsewhere is loaded, and the choice is sent again", async () => {
    const sent: { branch_version: number }[] = [];
    const fetch = vi.fn(async (_: string, { body }: { body: string }) => {
      sent.push(JSON.parse(body));
      const ok = sent.length > 1;
      const detail = { code: "stale_branch", version: 5 };
      return { ok, status: ok ? 200 : 409, json: async () => ({ detail }) };
    });
    vi.stubGlobal("fetch", fetch);
    server = playlist([], 5);
    await saveVoices(session, { host_a: "calm" });
    expect(sent.map((one) => one.branch_version)).toEqual([1, 5]);
    expect(fetch.mock.calls[0]?.[0]).toBe("/api/branches/branch/voices");
  });

  test("lines are counted once each, in the voice of their speaker", async () => {
    const split = playlist([{ id: "q", after: ["a", 1] }]);
    const count = linesReady(inVoice(split, "calm", "ab"));
    expect(count).toEqual({ ready: 2, total: 6 });
  });
});
