// Turns a playlist into sentences with times, and back (ES-01 section 3). No browser calls.
import type { Origin, Playlist, Position } from "./types";

export type Line = {
  key: string;
  segment: string;
  sentence: string;
  speaker: string;
  origin: Origin;
  chapter: number;
  question: string | null;
  words: string[];
  citations: string[];
  // Where the sound is. Times are seconds within the file.
  url: string;
  file: string;
  start: number;
  end: number;
  wordStarts: number[];
  // Where it is in the listener's copy, in seconds.
  at: number;
};

export type Timeline = {
  lines: Line[];
  total: number;
  original: number;
  added: number;
  chapters: { number: number; title: string; at: number; length: number }[];
};

/** The same file gets a new address each time the playlist is loaded. */
export const fileOf = (url: string) => url.split("?")[0] ?? url;

export type TimelineOptions = {
  /** Only the script, joined as in the master (ES-01 section 6). */
  scriptOnly?: boolean;
  /** Lines that stay in the file they are in, until a voice has finished. */
  kept?: Line[];
};

export function buildTimeline(
  playlist: Playlist,
  hold?: Line,
  options: TimelineOptions = {},
): Timeline {
  const lines: Line[] = [];
  let at = 0;
  let original = 0;
  const kept = new Map((options.kept ?? []).map((line) => [line.key, line]));
  for (const item of playlist.items) {
    const render = item.render;
    const sentences = playlist.segments[item.segment_version_id];
    if (!render || !sentences) continue;
    if (options.scriptOnly && item.origin !== "script") continue;
    const chapter = playlist.chapters.find((c) => c.number === item.chapter);
    const chapterFile = chapter?.audio ? fileOf(chapter.audio.url) : null;
    // A chapter file that arrives while this segment is playing waits until the next segment
    // (ES-01 section 3.2). Later segments of the same chapter use the new file.
    const keep =
      !!hold &&
      item.origin === "script" &&
      item.segment_version_id === hold.segment &&
      hold.file !== chapterFile;
    const starts =
      item.origin === "script" && !keep ? chapter?.audio?.starts : null;
    const begin = starts?.[item.segment_version_id];
    const whole = begin !== undefined && chapter?.audio;
    const base = whole ? begin / 1000 : 0;
    // In a chapter's file, a line lasts until the next one starts.
    const following = whole
      ? Object.values(chapter.audio?.starts ?? {}).filter((s) => s > begin)
      : [];
    const finish = following.length
      ? Math.min(...following) / 1000
      : base + render.duration_ms / 1000;
    const url = whole ? whole.url : render.url;
    for (let n = item.sentences[0]; n < item.sentences[1]; n++) {
      const text = sentences[n];
      const times = render.sentences[n];
      if (!text || !times) continue;
      const next = render.sentences[n + 1];
      const key = `${item.segment_version_id}:${text.id}`;
      const held = kept.get(key);
      const start = held?.start ?? base + times.start_ms / 1000;
      const end = held?.end ?? (next ? base + next.start_ms / 1000 : finish);
      lines.push({
        key,
        segment: item.segment_version_id,
        sentence: text.id,
        speaker: item.speaker_id,
        origin: item.origin,
        chapter: item.chapter,
        question: item.question_id,
        words: text.words,
        citations: text.citations,
        url: held?.url ?? url,
        file: held?.file ?? fileOf(url),
        start,
        end,
        wordStarts:
          held?.wordStarts ?? times.words.map(([from]) => base + from / 1000),
        at,
      });
      at += end - start;
      if (item.origin === "script") original += end - start;
    }
  }
  const chapters = playlist.chapters.map(({ number, title }) => {
    const mine = lines.filter((line) => line.chapter === number);
    const length = mine.reduce((sum, line) => sum + line.end - line.start, 0);
    return { number, title, at: mine[0]?.at ?? 0, length };
  });
  return { lines, total: at, original, added: at - original, chapters };
}

/** Whether the sound runs straight on from one line to the next, in one file. */
export function runsOn(a: Line | undefined, b: Line | undefined): boolean {
  return !!a && !!b && a.file === b.file && Math.abs(b.start - a.end) < 0.002;
}

export function wordAt(line: Line, time: number): number {
  let word = 0;
  while (
    word + 1 < line.wordStarts.length &&
    (line.wordStarts[word + 1] ?? Infinity) <= time
  )
    word++;
  return word;
}

/** The line and the time in its file for a time in the listener's copy. */
export function locate(
  timeline: Timeline,
  time: number,
): { index: number; time: number } {
  const { lines } = timeline;
  let index = lines.findLastIndex((line) => line.at <= Math.max(0, time));
  index = Math.max(0, index);
  const line = lines[index];
  if (!line) return { index: 0, time: 0 };
  const inside = Math.max(0, time) - line.at;
  return { index, time: Math.min(line.start + inside, line.end - 0.05) };
}

export function positionOf(line: Line, word: number): Position {
  return { segment_version_id: line.segment, sentence_id: line.sentence, word };
}

export function findPosition(
  lines: Line[],
  position: Position,
): { index: number; time: number } | null {
  const key = `${position.segment_version_id}:${position.sentence_id}`;
  const index = lines.findIndex((line) => line.key === key);
  const line = lines[index];
  if (!line) return null;
  // The first word starts with the line, so a breath before it is not cut off.
  const time = position.word
    ? (line.wordStarts[position.word] ?? line.start)
    : line.start;
  return { index, time };
}

/** Where to go on after a change: the same line, or the first later one that is still there. */
export function carryOver(
  before: Line[],
  index: number,
  after: Line[],
): { index: number; same: boolean } {
  const places = new Map(after.map((line, n) => [line.key, n]));
  for (let n = index; n < before.length; n++) {
    const found = places.get(before[n]?.key ?? "");
    if (found !== undefined) return { index: found, same: n === index };
  }
  return { index: Math.max(0, after.length - 1), same: false };
}

export function clock(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}
