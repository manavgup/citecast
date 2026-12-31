"use client";

import { useEffect } from "react";

import type { Session } from "@/lib/session";

/** Speeds offered by the player (ES-01 section 11). */
export const SPEEDS = [0.75, 1, 1.25, 1.5, 2];

export function nextSpeed(rate: number): number {
  const at = SPEEDS.indexOf(rate);
  return SPEEDS[(at + 1) % SPEEDS.length] ?? 1;
}

/** Space, arrows: play, seek 15 seconds, speed. Silent while typing (ES-01 section 8). */
export function usePlayerKeys(session: Session) {
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      const on = event.target as HTMLElement;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const typing = on.closest(
        "input:not([type='range']), textarea, select, [contenteditable='true']",
      );
      if (typing) return;

      if (event.key === " ") {
        // On a button, Space presses the button, as everywhere else.
        const slider = on.matches("input[type='range']");
        if (!slider && on.closest("a, button, summary, [data-keys]")) return;
        event.preventDefault();
        session.toggle();
        return;
      }

      // The chapter slider seeks with its own arrows. Tabs move with Left and Right.
      if (on.closest("[data-keys]")) return;
      if (
        on.closest("[role='tablist']") &&
        (event.key === "ArrowLeft" || event.key === "ArrowRight")
      )
        return;

      const at = SPEEDS.indexOf(session.snapshot.rate);
      const actions: Record<string, () => void> = {
        ArrowLeft: () => session.skip(-15),
        ArrowRight: () => session.skip(15),
        ArrowUp: () =>
          session.setRate(SPEEDS[Math.min(SPEEDS.length - 1, at + 1)] ?? 1),
        ArrowDown: () => session.setRate(SPEEDS[Math.max(0, at - 1)] ?? 1),
      };
      const act = actions[event.key];
      if (!act) return;
      event.preventDefault();
      act();
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [session]);
}
