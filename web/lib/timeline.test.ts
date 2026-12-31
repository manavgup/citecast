import { describe, expect, test } from "vitest";

import { playlist } from "./samples";
import {
  buildTimeline,
  carryOver,
  clock,
  findPosition,
  locate,
  positionOf,
  runsOn,
  wordAt,
} from "./timeline";

const asked = [
  { id: "q", after: ["a", 2] as [string, number] },
  { id: "r", after: ["b", 0] as [string, number] },
];

describe("the timeline [M5.1]", () => {
  test("a chapter's script runs on in one file", () => {
    const { lines } = buildTimeline(playlist());
    expect(lines.map((line) => line.file)).toEqual([
      ...Array(6).fill("/files/one"),
      "/files/c",
      "/files/c",
    ]);
    const joins = lines.slice(1).map((line, n) => runsOn(lines[n], line));
    expect(joins).toEqual([true, true, true, true, true, false, true]);
  });

  test("until a chapter file is ready, each segment uses its own file [M5.5]", () => {
    const waiting = playlist();
    waiting.chapters[0]!.audio = null;
    const { lines } = buildTimeline(waiting);
    expect(lines.map((line) => line.file)).toEqual([
      ...Array(3).fill("/files/a"),
      ...Array(3).fill("/files/b"),
      "/files/c",
      "/files/c",
    ]);
  });

  test("a chapter file that arrives mid-segment is used from the next segment [M5.5]", () => {
    const waiting = playlist();
    waiting.chapters[0]!.audio = null;
    const stay = buildTimeline(waiting).lines.filter(
      (line) => line.segment === "a",
    );
    const { lines } = buildTimeline(playlist(), false, stay);
    expect(
      lines.filter((line) => line.segment === "a").map((line) => line.file),
    ).toEqual(Array(3).fill("/files/a"));
    expect(lines.find((line) => line.segment === "b")?.file).toBe("/files/one");
  });

  test("an answer is a detour, and the script goes on at the same place in its file", () => {
    const { lines } = buildTimeline(playlist(asked.slice(0, 1)));
    expect(lines.map((line) => line.key)).toEqual([
      "a:s1",
      "a:s2",
      "q-ack:s1",
      "q-answer:s1",
      "q-bridge:s1",
      "a:s3",
      "b:s1",
      "b:s2",
      "b:s3",
      "c:s1",
      "c:s2",
    ]);
    expect(lines[1]?.end).toBe(lines[5]?.start);
    expect(runsOn(lines[1], lines[2])).toBe(false);
  });

  test("the original length never changes, and the rest is added", () => {
    const plain = buildTimeline(playlist());
    expect(plain.original).toBeCloseTo(8.12);
    expect(plain.added).toBeCloseTo(0);
    const changed = buildTimeline(playlist(asked));
    expect(changed.original).toBeCloseTo(plain.original);
    expect(changed.added).toBeCloseTo(6);
    expect(changed.total).toBeCloseTo(plain.original + 6);
    expect(changed.chapters.map((c) => c.at + c.length)).toEqual([
      changed.chapters[1]?.at,
      changed.total,
    ]);
  });

  test("every word can be found from its position, and from its time", () => {
    const timeline = buildTimeline(playlist(asked));
    timeline.lines.forEach((line, index) =>
      line.words.forEach((_, word) => {
        const place = findPosition(timeline.lines, positionOf(line, word));
        expect(place?.index).toBe(index);
        expect(wordAt(line, place?.time ?? -1)).toBe(word);
        const at = line.at + (place?.time ?? 0) - line.start;
        expect(locate(timeline, at + 0.001).index).toBe(index);
      }),
    );
    const gone = { segment_version_id: "x", sentence_id: "s1", word: 0 };
    expect(findPosition(timeline.lines, gone)).toBeNull();
  });

  test("times outside the episode stay inside it", () => {
    const timeline = buildTimeline(playlist());
    expect(locate(timeline, -5)).toEqual({ index: 0, time: 0 });
    expect(locate(timeline, 999).index).toBe(timeline.lines.length - 1);
  });

  test("after a change, playback goes on in the same line or the next one left", () => {
    const before = buildTimeline(playlist()).lines;
    const after = buildTimeline(playlist(asked)).lines;
    expect(carryOver(before, 2, after)).toEqual({ index: 5, same: true });
    // Inside the first answer when it is removed.
    expect(carryOver(after, 3, before)).toEqual({ index: 2, same: false });
  });

  test("times are shown in minutes and seconds", () => {
    expect([0, 59.6, 61, 671].map(clock)).toEqual([
      "0:00",
      "1:00",
      "1:01",
      "11:11",
    ]);
  });
});
