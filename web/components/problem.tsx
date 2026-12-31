"use client";

import type { ReactNode } from "react";

import type { Problem, Session } from "@/lib/session";
import { Alert, Button, ButtonLink, Tag, type TagTone } from "./ui";

/** Why there is no sound, or what the listener must know (ES-01 section 9). */
export function ProblemView({
  session,
  problem,
}: {
  session: Session;
  problem: Problem;
}) {
  const views: Record<Problem, [string, TagTone, string, string, ReactNode]> = {
    waiting: [
      "Waiting",
      "blue",
      "Waiting for the next part",
      "Playback starts again by itself.",
      <Button key="pause" onClick={() => session.pause()}>
        Pause
      </Button>,
    ],
    failed: [
      "Part failed",
      "red",
      "This part could not load",
      "Check your connection. Your place is kept.",
      <>
        <Button variant="primary" onClick={() => session.play()}>
          Try again
        </Button>
        <Button onClick={() => session.skipPart()}>Skip this part</Button>
      </>,
    ],
    blocked: [
      "Sound blocked",
      "neutral",
      "Press Play to start",
      "The browser stopped the sound from starting by itself.",
      <Button key="play" variant="primary" onClick={() => session.play()}>
        Play
      </Button>,
    ],
    removed: [
      "Access removed",
      "red",
      "You no longer have access",
      "This podcast is not open to you now. Playback stops after this line.",
      <ButtonLink key="back" href="/">
        Back to episodes
      </ButtonLink>,
    ],
    microphone: [
      "Microphone refused",
      "amber",
      "The microphone was refused",
      "The podcast keeps playing. Type your question instead.",
      <Button key="close" onClick={() => session.dismissProblem()}>
        Close
      </Button>,
    ],
  };
  const [label, tone, title, body, actions] = views[problem];
  return (
    <Alert>
      <div className="row">
        <Tag tone={tone}>{label}</Tag>
        <b>{title}</b>
      </div>
      <p>{body}</p>
      <div className="row">{actions}</div>
    </Alert>
  );
}
