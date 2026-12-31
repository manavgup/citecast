import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import type { Api } from "./api";
import { playlist, SilentSound, TestClock } from "./samples";
import { Session } from "./session";
import type { Playlist } from "./types";

/** The copy in another voice, for the lines that are ready. Each voice has its own speed. */
function inVoice(
  copy: Playlist,
  voices: Record<string, string>,
  ready: string[] | "all" = "all",
): Playlist {
  const items = copy.items.map((item) => {
    const speaker = item.speaker_id;
    const voice = voices[speaker];
    const allowed =
      ready === "all" || ready.includes(item.segment_version_id[0] ?? "");
    if (!item.render || !voice || voice === item.render.voice || !allowed)
      return item;
    const speed = 1 + voice.length / 10;
    const sentences = item.render.sentences.map((sentence) => ({
      ...sentence,
      start_ms: sentence.start_ms * speed,
      words: sentence.words.map(([from, to]): [number, number] => [
        from * speed,
        to * speed,
      ]),
    }));
    return {
      ...item,
      render: {
        ...item.render,
        voice,
        url: `/files/${item.segment_version_id}-${voice}?signature=1`,
        duration_ms: item.render.duration_ms * speed,
        sentences,
      },
    };
  });
  // After a voice change the chapter file for the new voices is not ready yet.
  const chapters = copy.chapters.map((one) => ({ ...one, audio: null }));
  return { ...copy, voices, items, chapters };
}

function withSpeakers(copy: Playlist): Playlist {
  return {
    ...copy,
    items: copy.items.map((item) => {
      const speaker_id = item.segment_version_id.startsWith("b")
        ? "host_b"
        : "host_a";
      return {
        ...item,
        speaker_id,
        render: item.render
          ? {
              ...item.render,
              voice: speaker_id === "host_b" ? "bright" : "warm",
            }
          : null,
      };
    }),
    voices: { host_a: "warm", host_b: "bright" },
  };
}

let sound: SilentSound;
let clock: TestClock;
let server: Playlist;
let session: Session;
let heard: (version: number) => void;

const here = () => {
  const { heard, timeline } = session.read();
  const line = timeline.lines[heard.index];
  return `${line?.key} ${heard.word} ${line?.file}`;
};
const load = async (copy: Playlist) => {
  server = copy;
  heard(copy.version);
  await clock.pass(1);
};

beforeEach(() => {
  sound = new SilentSound();
  clock = new TestClock();
  server = withSpeakers(playlist());
  const api = {
    playlist: async () => server,
    follow: (
      _branch: string,
      _seen: number,
      onChange: (version: number) => void,
    ) => {
      heard = onChange;
      return () => {};
    },
    saveProgress: async () => {},
  } as unknown as Api;
  session = new Session(api, sound, server, "device", null, clock);
});
afterEach(() => vi.unstubAllGlobals());

describe("a change of voice [M5.7]", () => {
  test("the part that plays finishes in the old voice, and the next one is new", async () => {
    session.play();
    session.goToWord(0, 1);
    expect(here()).toBe("a:s1 1 /files/one");
    await load(
      inVoice(withSpeakers(playlist([], 2)), {
        host_a: "calm",
        host_b: "bright",
      }),
    );
    // Nothing moved, in the middle of a sentence, and the chapter file stays until this segment ends.
    expect([here(), sound.heard.time]).toEqual(["a:s1 1 /files/one", 0.5]);
    sound.finishLine();
    sound.finishLine();
    expect(here()).toBe("a:s3 0 /files/one");
    sound.finishLine();
    expect([here(), sound.playing]).toEqual(["b:s1 0 /files/b", true]);
    // What was heard in the old voice is in the new one if the listener goes back.
    await clock.pass(1);
    session.goToWord(0, 1);
    expect(here()).toBe("a:s1 1 /files/a-calm");
  });

  test("a part that is not ready plays in the old voice", async () => {
    session.play();
    await load(
      inVoice(
        withSpeakers(playlist([], 2)),
        { host_a: "calm", host_b: "clear" },
        ["c"],
      ),
    );
    for (let n = 0; n < 3; n++) sound.finishLine();
    expect(here()).toBe("b:s1 0 /files/b");
    await load(
      inVoice(
        withSpeakers(playlist([], 3)),
        { host_a: "calm", host_b: "clear" },
        ["b", "c"],
      ),
    );
    for (let n = 0; n < 2; n++) sound.finishLine();
    expect(here()).toBe("b:s3 0 /files/b");
    sound.finishLine();
    expect([here(), sound.playing]).toEqual(["c:s1 0 /files/c-calm", true]);
  });

  test("paused, it goes on at the same word in the new voice", async () => {
    session.goToWord(1, 1);
    await load(
      inVoice(withSpeakers(playlist([], 2)), {
        host_a: "calm",
        host_b: "bright",
      }),
    );
    expect(here()).toBe("a:s2 1 /files/a-calm");
    expect(sound.heard.time).toBeCloseTo(1.5 * 1.4);
  });

  test("pausing in the old voice, and playing again in the new one", async () => {
    session.play();
    session.goToWord(1, 1);
    await load(
      inVoice(withSpeakers(playlist([], 2)), {
        host_a: "calm",
        host_b: "bright",
      }),
    );
    expect(here()).toBe("a:s2 1 /files/one");
    session.pause();
    await clock.pass(1);
    expect(here()).toBe("a:s2 1 /files/a-calm");
  });

  test("changing one speaker leaves the other speaker's lines in their file [SPK-003]", async () => {
    session.play();
    session.goToWord(3, 0);
    await load(
      inVoice(withSpeakers(playlist([], 2)), {
        host_a: "calm",
        host_b: "bright",
      }),
    );
    // host_b did not change, so after this segment the old file of b is still used until a new chapter file exists.
    expect(here()).toBe("b:s1 0 /files/one");
    sound.finishLine();
    sound.finishLine();
    sound.finishLine();
    expect(here()).toBe("c:s1 0 /files/c-calm");
    expect(
      session
        .read()
        .playlist.items.filter((item) => item.speaker_id === "host_b")
        .every((item) => item.render?.voice === "bright"),
    ).toBe(true);
  });

  test("a chapter file for the new voices is used from the next segment [M5.5]", async () => {
    session.play();
    session.goToWord(1, 1);
    const next = inVoice(withSpeakers(playlist([], 2)), {
      host_a: "calm",
      host_b: "bright",
    });
    next.chapters[0]!.audio = {
      url: "/files/one-calm?signature=1",
      starts: { a: 0, b: 3120 },
    };
    await load(next);
    expect(here()).toBe("a:s2 1 /files/one");
    sound.finishLine();
    sound.finishLine();
    expect(here()).toBe("b:s1 0 /files/one-calm");
  });

  test("the totals are right while a part finishes in the old voice", async () => {
    session.play();
    await load(
      inVoice(withSpeakers(playlist([], 2)), {
        host_a: "calm",
        host_b: "bright",
      }),
    );
    const { lines, total, original } = session.read().timeline;
    const sum = lines.reduce((all, line) => all + line.end - line.start, 0);
    expect(total).toBeCloseTo(sum);
    expect(original).toBeCloseTo(sum);
  });

  test("the place is kept after 20 changes, paused and playing [M5.7]", async () => {
    const voices = [
      { host_a: "calm", host_b: "bright" },
      { host_a: "warm", host_b: "clear" },
      { host_a: "calm", host_b: "clear" },
    ];
    const places = session.read().timeline.lines.length;
    for (const playing of [false, true]) {
      for (let index = 0; index < places; index++) {
        session.goToWord(index, 1);
        const { key, segment } = session.read().timeline.lines[index] ?? {};
        for (let n = 0; n < 20; n++) {
          if (playing) session.play();
          const before = here();
          const version = server.version + 1;
          const chosen = voices[n % 3] ?? voices[0]!;
          await load(inVoice(withSpeakers(playlist([], version)), chosen));
          const voice = chosen[segment === "b" ? "host_b" : "host_a"];
          const file =
            voice === "warm" || voice === "bright"
              ? `/files/${segment}`
              : `/files/${segment}-${voice}`;
          expect(here()).toBe(playing ? before : `${key} 1 ${file}`);
          if (playing) session.pause();
          await clock.pass(1);
          expect(here()).toBe(`${key} 1 ${file}`);
        }
      }
    }
  });
});
