"use client";

import { useState, type ReactNode } from "react";

import type { Notice, Session, Snapshot } from "@/lib/session";
import { ProblemView } from "./problem";

export function AskBox({ session, now }: { session: Session; now: Snapshot }) {
  const [draft, setDraft] = useState("");
  const { notice, playlist, problem } = now;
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
              <button
                key={idea}
                type="button"
                className="button"
                onClick={() => ask(idea)}
              >
                {idea}
              </button>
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
        <input
          aria-label="Your question"
          placeholder="Ask about this podcast"
          maxLength={1000}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <button className="primary" disabled={!draft.trim()}>
          Ask
        </button>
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
    <button type="button" className="button" onClick={() => session.dismiss()}>
      {label}
    </button>
  );
  const cancel = (label: string) => (
    <button
      type="button"
      className="button"
      onClick={() => void session.cancel()}
    >
      {label}
    </button>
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
          <button
            type="button"
            className="button"
            onClick={() => onEdit(notice.text)}
          >
            Edit question
          </button>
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
          <button
            type="button"
            className="primary"
            onClick={() => session.playLate(notice.question)}
          >
            Play it
          </button>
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
          <button
            type="button"
            className="button"
            onClick={() => void session.retry(notice.question, notice.text)}
          >
            Try audio again
          </button>
          {close()}
        </>,
      );
    case "failed":
      if (notice.unsent)
        return box(
          "Not sent",
          "amber",
          "Your question was not sent",
          <>
            {said(notice.text)}
            <p className="quiet">
              Your text is kept, and the podcast still plays.
            </p>
          </>,
          <>
            <button
              type="button"
              className="primary"
              onClick={() => void session.retry(null, notice.text)}
            >
              Send again
            </button>
            {close()}
          </>,
        );
      return box(
        "Failed",
        "red",
        "Your question could not be answered",
        said(notice.text),
        <>
          <button
            type="button"
            className="primary"
            onClick={() => void session.retry(notice.question, notice.text)}
          >
            Try again
          </button>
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
          <button
            type="button"
            className="primary"
            onClick={() => void session.remove(notice.question, true)}
          >
            Remove all
          </button>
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
