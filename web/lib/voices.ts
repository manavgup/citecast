// Choosing voices, and finishing the part that is playing in its old voice (ES-01 section 5).
import { ApiError, call } from "./api";
import type { Session } from "./session";
import type { Line } from "./timeline";
import type { Playlist } from "./types";

export type Voice = { id: string; label: string; preview: string };

export const offeredVoices = () =>
  call<{ voices: Voice[] }>("GET", "/voices").then((r) => r.voices);

export async function saveVoices(
  session: Pick<Session, "read" | "refresh">,
  voices: Record<string, string>,
) {
  for (let tries = 0; ; tries++) {
    const { branch_id, version } = session.read().playlist;
    const body = { branch_version: version, voices };
    try {
      await call("PUT", `/branches/${branch_id}/voices`, body);
      break;
    } catch (error) {
      const stale = error instanceof ApiError && error.code === "stale_branch";
      if (!stale || tries >= 2) throw error;
      await session.refresh();
    }
  }
  // Saved. If this fails, the copy's event stream loads it.
  await session.refresh().catch(() => {});
}

/** How many lines have audio in the voice chosen for their speaker. */
export function linesReady({ items, voices }: Playlist) {
  const lines = new Map(items.map((item) => [item.segment_version_id, item]));
  const ready = [...lines.values()].filter(
    (item) => item.render?.voice === voices[item.speaker_id],
  );
  return { ready: ready.length, total: lines.size };
}

/**
 * The lines to go on playing from the old file, so that a voice never changes in the middle.
 * None if the sound of the line that is playing did not change.
 */
export function partToFinish(
  before: Line[],
  index: number,
  after: Line[],
  to: number,
): Line[] {
  const now = before[index];
  if (!now || after[to]?.file === now.file) return [];
  let [first, last] = [to, to];
  while (after[first - 1]?.segment === now.segment) first--;
  while (after[last + 1]?.segment === now.segment) last++;
  const keys = new Set(after.slice(first, last + 1).map((line) => line.key));
  return before.filter((line) => keys.has(line.key) && line.file === now.file);
}
