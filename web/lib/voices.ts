// Finishing the part that is playing in its old voice (ES-01 section 5).
import type { Line } from "./timeline";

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
