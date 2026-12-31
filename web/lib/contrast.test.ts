import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, test } from "vitest";

import { contrast, tokensFromCss } from "./contrast";

const css = readFileSync(
  join(dirname(fileURLToPath(import.meta.url)), "../app/globals.css"),
  "utf8",
);
const tokens = tokensFromCss(css);

/** Text on the surface it sits on. ES-01 section 8: at least 4.5:1. */
const TEXT: [string, string, string][] = [
  ["ink", "white", "body on a card"],
  ["ink", "page", "body on the page"],
  ["quiet", "white", "quiet text on a card"],
  ["quiet", "page", "quiet text on the page"],
  ["quiet", "green-soft", "quiet text on an answer"],
  ["blue-text", "white", "links on a card"],
  ["blue-text", "blue-soft", "links on a blue tag"],
  ["white", "blue", "primary button"],
  ["white", "blue-text", "primary button, hovered"],
  ["white", "navy", "player on navy"],
  ["on-navy", "navy", "quiet text on navy"],
  ["added", "navy", "added time on navy"],
  ["played", "navy", "played time on navy"],
  ["green", "green-soft", "green tag"],
  ["green", "white", "green text on a card"],
  ["amber", "amber-soft", "amber tag"],
  ["amber", "white", "amber text on a card"],
  ["red", "red-soft", "red tag"],
  ["red", "white", "red text on a card"],
  ["ink", "tag", "neutral tag"],
  ["ink", "cite", "quoted passage"],
];

/** Focus rings and control edges. WCAG 2.2: at least 3:1 against what is beside them.
 *  One colour cannot sit on both white and navy, so the player uses a second ring. */
const NON_TEXT: [string, string, string][] = [
  ["focus", "white", "focus on a card"],
  ["focus", "page", "focus on the page"],
  ["focus", "blue", "focus on a primary button"],
  ["focus-on-dark", "navy", "focus on navy"],
  ["edge", "white", "field and button edge"],
];

describe("colours, type and contrast [PLY-001] [M6.1]", () => {
  test("the stylesheet names the Phase 1 colours and Inter", () => {
    expect(css).toMatch(/"Inter Variable"/);
    expect(tokens.ink).toBe("#14212b");
    expect(tokens.navy).toBe("#173c55");
    expect(tokens.blue).toBe("#2563eb");
    expect(tokens["focus"]).toBeTruthy();
    expect(tokens["focus-on-dark"]).toBeTruthy();
    expect(tokens["touch"]).toBe("44px");
    expect(tokens["text"]).toBe("15px");
  });

  test.each(TEXT)("%s on %s (%s) is at least 4.5:1", (fg, bg) => {
    const front = tokens[fg] ?? (fg === "white" ? "#ffffff" : "");
    const back = tokens[bg] ?? (bg === "white" ? "#ffffff" : "");
    expect(front, fg).toMatch(/^#/);
    expect(back, bg).toMatch(/^#/);
    expect(contrast(front, back)).toBeGreaterThanOrEqual(4.5);
  });

  test.each(NON_TEXT)("%s against %s (%s) is at least 3:1", (fg, bg) => {
    const front = tokens[fg] ?? "";
    const back = tokens[bg] ?? (bg === "white" ? "#ffffff" : "");
    expect(contrast(front, back)).toBeGreaterThanOrEqual(3);
  });
});
