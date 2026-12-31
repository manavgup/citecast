"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

import type { Notice, Session, Snapshot } from "@/lib/session";
import { Button, Field, Tag, type TagTone } from "./ui";

export function AskBox({ session, now }: { session: Session; now: Snapshot }) {
  const [draft, setDraft] = useState("");
  const began = useRef(0);
  const fromPointer = useRef(false);
  const wasCapturing = useRef(false);
  const { notice, playlist, capturing, spoken } = now;
  const ask = (text: string) => {
    if (!text.trim()) return;
    setDraft("");
    void session.ask(text);
  };
  const edit = (text: string) => {
    void session.cancel();
    setDraft(text);
  };
  const asked = new Set(
    playlist.questions
      .filter((q) => q.state !== "removed")
      .map((q) => q.text.toLowerCase()),
  );
  const ideas = playlist.suggestions.filter((s) => !asked.has(s.toLowerCase()));

  return (
    <section className="ask" aria-label="Ask a question">
      <div aria-live="polite">
        {notice && (
          <NoticeView session={session} notice={notice} onEdit={edit} />
        )}
        {capturing && <Capturing session={session} />}
        {spoken && !capturing && (
          <div className="notice">
            <p>Type the question you asked, then send it.</p>
            <div className="row">
              <Button onClick={() => void session.cancel()}>Cancel</Button>
            </div>
          </div>
        )}
      </div>
      {!notice && !capturing && ideas.length > 0 && (
        <>
          <p className="quiet">
            This demonstration has prepared answers to a few questions. Try one:
          </p>
          <div className="suggestions">
            {ideas.map((idea) => (
              <Button key={idea} onClick={() => ask(idea)}>
                {idea}
              </Button>
            ))}
          </div>
        </>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          ask(draft);
        }}
      >
        <Field
          label="Your question"
          placeholder="Ask about this podcast"
          maxLength={1000}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <Button
          aria-pressed={capturing}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            fromPointer.current = true;
            began.current = Date.now();
            wasCapturing.current = capturing;
            if (!capturing) session.talk();
          }}
          onPointerUp={() => {
            const hold = Date.now() - began.current >= 400;
            if (!session.read().capturing) return;
            // Hold to talk, or tap to stop after a tap that started it.
            if (hold || wasCapturing.current) session.stopTalk();
          }}
          onClick={() => {
            if (fromPointer.current) {
              fromPointer.current = false;
              return;
            }
            session.talk();
          }}
        >
          Talk
        </Button>
        <Button variant="primary" type="submit" disabled={!draft.trim()}>
          Ask
        </Button>
      </form>
    </section>
  );
}

function Capturing({ session }: { session: Session }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const tick = window.setInterval(
      () => setSeconds(Math.floor((Date.now() - started) / 1000)),
      250,
    );
    return () => clearInterval(tick);
  }, []);
  const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  return (
    <div className="notice capturing">
      <div className="row">
        <span className="tag blue">Talking</span>
        <b>Audio paused</b>
        <span aria-live="off">{clock}</span>
      </div>
      <p className="quiet">Stop, then type the question you asked.</p>
      <div className="row">
        <Button onClick={() => session.stopTalk()}>Stop</Button>
        <Button onClick={() => void session.cancel()}>Cancel</Button>
      </div>
    </div>
  );
}

function NoticeView({
  session,
  notice,
  onEdit,
}: {
  session: Session;
  notice: Notice;
  onEdit: (text: string) => void;
}) {
  const close = (label = "Close") => (
    <Button onClick={() => session.dismiss()}>{label}</Button>
  );
  const cancel = (label: string) => (
    <Button onClick={() => void session.cancel()}>{label}</Button>
  );
  const tone = (colour: string): TagTone =>
    colour === "green" ||
    colour === "blue" ||
    colour === "amber" ||
    colour === "red"
      ? colour
      : "neutral";
  const box = (
    label: string,
    colour: string,
    title: string,
    body: ReactNode,
    actions: ReactNode,
  ) => (
    <div className="notice">
      <div className="row">
        <Tag tone={tone(colour)}>{label}</Tag>
        <b>{title}</b>
      </div>
      {body}
      <div className="row">{actions}</div>
    </div>
  );
  const said = (text: string) => <p className="said">{text}</p>;
  const example = <Tag tone="green">Example answer</Tag>;

  switch (notice.kind) {
    case "next":
      return box(
        "After this sentence",
        "blue",
        "Your question is next",
        said(notice.text),
        cancel("Cancel"),
      );
    case "checking":
      return box(
        "Checking",
        "blue",
        "Looking for the answer",
        said(notice.text),
        <>
          {cancel("Cancel and resume")}
          <Button onClick={() => onEdit(notice.text)}>Edit question</Button>
        </>,
      );
    case "later":
      return box(
        "Taking longer",
        "blue",
        "Your podcast has resumed",
        said("The answer will be added where you asked."),
        cancel("Cancel"),
      );
    case "ready":
      return box(
        "Late answer",
        "green",
        "Your answer is ready",
        <>
          {said(notice.text)}
          {example}
        </>,
        <>
          <Button
            variant="primary"
            onClick={() => session.playLate(notice.question)}
          >
            Play it
          </Button>
          {close("Later")}
        </>,
      );
    case "waiting":
      return box(
        "Waiting",
        "",
        "One question at a time",
        said(`Next: ${notice.text}`),
        close(),
      );
    case "part_covered":
      return box(
        "Part covered",
        "amber",
        "The documents cover some of this",
        <>
          {said(notice.said)}
          {example}
          <p className="quiet">
            What the documents do say is added to your copy. Nothing was
            invented for the rest.
          </p>
        </>,
        close(),
      );
    case "not_covered":
      return notice.said
        ? box(
            "Not covered",
            "amber",
            "Not in the documents",
            <>
              {said(notice.said)}
              <p className="quiet">
                No answer was invented, and nothing was added to your copy.
              </p>
            </>,
            close(),
          )
        : box(
            "Demonstration",
            "amber",
            "There is no prepared answer to that",
            <>
              {said(notice.text)}
              <p className="quiet">
                This version knows a fixed set of questions. Answers to any
                question come in a later phase.
              </p>
            </>,
            close(),
          );
    case "text_only":
      return box(
        "Text only",
        "amber",
        "Answer ready, audio failed",
        <>
          {said(notice.said)}
          {example}
        </>,
        <>
          <Button
            onClick={() => void session.retry(notice.question, notice.text)}
          >
            Try audio again
          </Button>
          {close()}
        </>,
      );
    case "failed":
      return box(
        "Failed",
        "red",
        "Your question could not be answered",
        said(notice.text),
        <>
          <Button
            variant="primary"
            onClick={() => void session.retry(notice.question, notice.text)}
          >
            Try again
          </Button>
          {close()}
        </>,
      );
    case "remove": {
      const many = notice.followups === 1 ? "follow-up" : "follow-ups";
      return box(
        "Remove",
        "amber",
        "Remove this question?",
        said(
          `Its ${notice.followups} ${many} will be removed too. The podcast goes back to how it was.`,
        ),
        <>
          <Button
            variant="primary"
            onClick={() => void session.remove(notice.question, true)}
          >
            Remove all
          </Button>
          {close("Keep")}
        </>,
      );
    }
    case "blocked":
      return box(
        "Paused",
        "",
        "Your browser stopped the sound",
        <p>Press Play to start it.</p>,
        close(),
      );
    case "trouble":
      return box(
        "Problem",
        "red",
        "This part could not load",
        <p>Check your connection, then press Play.</p>,
        close(),
      );
  }
}
