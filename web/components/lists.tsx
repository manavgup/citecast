"use client";

import type { Session, Snapshot } from "@/lib/session";
import { AnswerLabel } from "./answer-label";
import { clock, findPosition } from "@/lib/timeline";
import type { QuestionState } from "@/lib/types";

export function Chapters({
  now,
  onPlay,
}: {
  now: Snapshot;
  onPlay: (at: number) => void;
}) {
  const { timeline, heard } = now;
  const current = timeline.lines[heard.index]?.chapter;
  return (
    <>
      <h2>Chapters</h2>
      <div className="list">
        {timeline.chapters.map((chapter) => (
          <div className="chapter" key={chapter.number}>
            <div>
              <b>
                {chapter.number}. {chapter.title}
              </b>
              <p className="quiet">
                {clock(chapter.at)} · {clock(chapter.length)} long
              </p>
            </div>
            <div className="row">
              {chapter.number === current && (
                <span className="tag blue">You are here</span>
              )}
              <button
                type="button"
                className="button"
                aria-label={`Play chapter ${chapter.number}`}
                onClick={() => onPlay(chapter.at)}
              >
                Play
              </button>
            </div>
          </div>
        ))}
      </div>
      {!now.original && (
        <p className="quiet">Times include your own questions.</p>
      )}
    </>
  );
}

const STATES: Partial<Record<QuestionState, [string, string]>> = {
  captured: ["Being prepared", "blue"],
  preparing: ["Being prepared", "blue"],
  inserted: ["Answered", "green"],
  not_covered: ["Not answered", "amber"],
  text_only: ["Text only", "amber"],
  failed: ["Failed", "red"],
};

export function MyQuestions({
  session,
  now,
}: {
  session: Session;
  now: Snapshot;
}) {
  const { lines } = now.timeline;
  const asked = now.playlist.questions.filter((q) => STATES[q.state]);
  if (asked.length === 0)
    return (
      <>
        <h2>My questions</h2>
        <p>
          Questions you ask appear here. The answers join your own copy of the
          episode.
        </p>
      </>
    );
  return (
    <>
      <h2>My questions</h2>
      <div className="list">
        {asked.map((question) => {
          const [state, colour] = STATES[question.state] ?? ["", ""];
          const label =
            question.state === "inserted" && !now.playlist.made_from_documents
              ? "Example answer"
              : state;
          const inside = lines.find((l) => l.question === question.question_id);
          const place = findPosition(lines, question.anchor);
          const at = inside?.at ?? (place && lines[place.index]?.at);
          const id = question.question_id;
          return (
            <div
              key={id}
              className={question.parent_question_id ? "followup" : undefined}
            >
              <div className="row">
                <span className="quiet">
                  {at !== null && at !== undefined && clock(at)}
                  {question.parent_question_id && ", follow-up"}
                </span>
                <span className={`tag ${colour}`}>{label}</span>
              </div>
              <p className="question">{question.text}</p>
              {question.result.text && <p>{question.result.text}</p>}
              {question.state === "text_only" && (
                <p className="quiet">
                  <AnswerLabel
                    playlist={now.playlist}
                    test={question.result.test_model}
                  />
                </p>
              )}
              <div className="row">
                {at !== null && at !== undefined && (
                  <button
                    type="button"
                    className="button"
                    onClick={() => {
                      session.seek(at + 0.01);
                      session.play();
                    }}
                  >
                    {inside ? "Play answer" : "Go to this point"}
                  </button>
                )}
                {["failed", "text_only"].includes(question.state) && (
                  <button
                    type="button"
                    className="button"
                    onClick={() => void session.retry(id, question.text)}
                  >
                    Try again
                  </button>
                )}
                {inside && (
                  <button
                    type="button"
                    className="button"
                    onClick={() => void session.remove(id)}
                  >
                    Remove from my copy
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </>
  );
}
