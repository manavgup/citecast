"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

import type { Notice, Session, Snapshot } from "@/lib/session";
import { ProblemView } from "./problem";
import { Button, Field } from "./ui";

export function AskBox({ session, now }: { session: Session; now: Snapshot }) {
  const [draft, setDraft] = useState("");
  const box = useRef<HTMLInputElement>(null);
  const { notice, playlist, problem } = now;
  const ask = (text: string) => {
    if (!text.trim()) return;
    setDraft("");
    void session.ask(text).then((sent) => {
      if (!sent) setDraft(text);
    });
  };
  const edit = (text: string) => {
    void session.cancel();
    setDraft(text);
  };
  const talk = async () => {
    const wasPlaying = now.playing;
    session.pause();
    try {
      const media = navigator.mediaDevices;
      if (!media?.getUserMedia) throw new Error("no microphone");
      const stream = await media.getUserMedia({ audio: true });
      stream.getTracks().forEach((track) => track.stop());
    } catch {
      if (wasPlaying) session.play();
      session.microphoneRefused();
    }
  };
  const asked = new Set(
    playlist.questions
      .filter((q) => q.state !== "removed")
      .map((q) => q.text.toLowerCase()),
  );
  const ideas = playlist.suggestions.filter((s) => !asked.has(s.toLowerCase()));

  useEffect(() => {
    if (problem === "microphone") box.current?.focus();
  }, [problem]);

  return (
    <section className="ask" aria-label="Ask a question">
      <div aria-live="polite" className="notices">
        {problem && <ProblemView session={session} problem={problem} />}
        {notice && (
          <NoticeView session={session} notice={notice} onEdit={edit} />
        )}
      </div>
      {!notice && !problem && ideas.length > 0 && (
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
        hidden={problem === "removed"}
        onSubmit={(event) => {
          event.preventDefault();
          ask(draft);
        }}
      >
        <Field
          ref={box}
          label="Your question"
          placeholder="Ask about this podcast"
          maxLength={1000}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <Button type="button" onClick={() => void talk()}>
          Talk
        </Button>
        <Button variant="primary" type="submit" disabled={!draft.trim()}>
          Ask
        </Button>
      </form>
    </section>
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
  const box = (
    label: string,
    colour: string,
    title: string,
    body: ReactNode,
    actions: ReactNode,
  ) => (
    <div className="notice">
      <div className="row">
        <span className={`tag ${colour}`}>{label}</span>
        <b>{title}</b>
      </div>
      {body}
      <div className="row">{actions}</div>
    </div>
  );
  const said = (text: string) => <p className="said">{text}</p>;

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
        said(notice.text),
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
        said(notice.said),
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
      if (notice.unsent)
        return box(
          "Not sent",
          "amber",
          "Your question could not be sent",
          <>
            {said(notice.text)}
            <p className="quiet">
              Your text is kept, and the podcast still plays.
            </p>
          </>,
          <>
            <Button
              variant="primary"
              onClick={() => void session.retry(null, notice.text)}
            >
              Send again
            </Button>
            {close()}
          </>,
        );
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
    case "trouble":
      return box(
        "Problem",
        "red",
        "That did not work",
        <p>
          Citecast could not be reached. The podcast still plays. Try again in a
          moment.
        </p>,
        close(),
      );
  }
}
