"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import type { Problem, Session } from "@/lib/session";

/** Why there is no sound, and what the listener can do (ES-01 section 9). */
export function ProblemView({
  session,
  problem,
}: {
  session: Session;
  problem: Problem;
}) {
  const button = (label: string, act: () => void, main = false) => (
    <button type="button" className={main ? "primary" : "button"} onClick={act}>
      {label}
    </button>
  );
  const views: Record<Problem, [string, string, string, string, ReactNode]> = {
    waiting: [
      "Waiting",
      "blue",
      "Waiting for the next part",
      "Playback starts again by itself.",
      button("Pause", () => session.pause()),
    ],
    failed: [
      "Part failed",
      "red",
      "This part could not load",
      "Check your connection. Your place is kept.",
      <>
        {button("Try again", () => session.play(), true)}
        {button("Skip this part", () => session.skipPart())}
      </>,
    ],
    blocked: [
      "Sound blocked",
      "",
      "Press Play to start",
      "The browser stopped the sound from starting by itself.",
      button("Play", () => session.play(), true),
    ],
    removed: [
      "Access removed",
      "red",
      "You no longer have access",
      "This podcast is not open to you now. Playback stops after this line.",
      <Link key="back" className="button" href="/">
        Back to episodes
      </Link>,
    ],
  };
  const [label, colour, title, body, actions] = views[problem];
  return (
    <div className="notice">
      <div className="row">
        <span className={`tag ${colour}`}>{label}</span>
        <b>{title}</b>
      </div>
      <p>{body}</p>
      <div className="row">{actions}</div>
    </div>
  );
}
