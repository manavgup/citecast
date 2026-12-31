"use client";

import { useRef, useState, type ReactNode } from "react";

import type { Notice, Session, Snapshot } from "@/lib/session";
import { AnswerLabel } from "./answer-label";
import { ProblemView } from "./problem";
import { Talk } from "./talk";

export function AskBox({ session, now }: { session: Session; now: Snapshot }) {
  const [draft, setDraft] = useState("");
  const box = useRef<HTMLInputElement>(null);
  const [talking, setTalking] = useState(false);
  const { notice, playlist, problem } = now;
  const ask = (text: string) => {
    if (!text.trim()) return;
    setDraft("");
    void session.ask(text);
  };
  const edit = (text: string) => {
    // The question of an older notice has ended. Another one may be on its way by now.
    if (notice?.kind === "checking") void session.cancel();
    else session.dismiss();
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
          <NoticeView
            session={session}
            notice={notice}
            playlist={playlist}
            onEdit={edit}
          />
        )}
      </div>
      {!notice && !problem && !talking && ideas.length > 0 && (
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
      {playlist.asking !== "on" && problem !== "removed" && (
        <p className="quiet">
          {playlist.asking === "off"
            ? "Questions are switched off for this episode."
            : "Questions need a language model, and none is set."}
        </p>
      )}
      {playlist.asking === "on" && playlist.voice && problem !== "removed" && (
        <Talk
          session={session}
          branch={playlist.branch_id}
          onOpen={setTalking}
          // Later, because the box may still be hidden.
          onType={() => setTimeout(() => box.current?.focus())}
        />
      )}
      <form
        hidden={problem === "removed" || playlist.asking !== "on" || talking}
        onSubmit={(event) => {
          event.preventDefault();
          ask(draft);
        }}
      >
        <input
          ref={box}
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
  playlist,
  onEdit,
}: {
  session: Session;
  notice: Notice;
  playlist: Snapshot["playlist"];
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
  const editButton = (text: string) => (
    <button type="button" className="button" onClick={() => onEdit(text)}>
      Edit question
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
        notice.step === "checking" || notice.step === "speaking"
          ? "Checking it against the documents"
          : "Looking for the answer",
        said(notice.text),
        <>
          {cancel("Cancel and resume")}
          {editButton(notice.text)}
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
    case "part":
      return box(
        "Part covered",
        "amber",
        "The documents answer part of this",
        <p>
          {notice.missing
            ? `Not in the documents: ${notice.missing}`
            : "The rest could not be supported from the documents."}
        </p>,
        close(),
      );
    case "more": {
      const { chapter } = notice.place;
      const found = playlist.chapters.find(
        (one) => one.number === chapter,
      )?.title;
      const title = found === `Chapter ${chapter}` ? null : found;
      return box(
        "More later",
        "blue",
        "There is more to come",
        <p>
          Chapter {chapter}
          {title && `, ${title},`} says more about this.
        </p>,
        <>
          <button
            type="button"
            className="primary"
            onClick={() => session.jump(notice.place)}
          >
            Jump there
          </button>
          {close("Keep listening")}
        </>,
      );
    }
    case "back":
      return box(
        "Jumped ahead",
        "blue",
        "You jumped to a later part",
        null,
        <>
          <button
            type="button"
            className="primary"
            onClick={() => session.goBack(notice.place)}
          >
            Back to where I was
          </button>
          {close("Stay here")}
        </>,
      );
    case "not_covered":
      return notice.reason === "not_supported"
        ? box(
            "Not covered",
            "amber",
            "Not supported by the documents",
            <p>
              We wrote an answer, but could not support it from the documents.
              Nothing was added to your copy.
            </p>,
            <>
              {close()}
              {editButton(notice.text)}
            </>,
          )
        : notice.said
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
              <>
                {close()}
                {editButton(notice.text)}
              </>,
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
          <p className="quiet">
            <AnswerLabel playlist={playlist} test={notice.test} />
          </p>
        </>,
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
              {notice.code === "too_many_questions"
                ? "You asked many questions in the last hour. Try again later."
                : "Your text is kept, and the podcast still plays."}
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
