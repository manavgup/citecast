"use client";

import { useEffect, useRef } from "react";

import type { Session, Snapshot } from "@/lib/session";
import { clock, findPosition, type Line } from "@/lib/timeline";
import type { Question, QuestionState } from "@/lib/types";

import { AnswerLabel } from "./answer-label";
import { askedRanges } from "./transport";
import { Alert, Button, Tag, type TagTone } from "./ui";

/** Original script time and time added by questions, for one chapter (ES-01 3.5). */
function chapterLengths(lines: Line[], chapter: number) {
  const mine = lines.filter((line) => line.chapter === chapter);
  const length = mine.reduce((sum, line) => sum + line.end - line.start, 0);
  const original = mine
    .filter((line) => line.origin === "script")
    .reduce((sum, line) => sum + line.end - line.start, 0);
  return { original, added: length - original, length };
}

function lengthLabel(original: number, added: number, length: number) {
  const base = `${clock(length)} long`;
  return added >= 0.5 ? `${base} (${clock(original)} + ${clock(added)})` : base;
}

export function Chapters({
  now,
  onPlay,
}: {
  now: Snapshot;
  onPlay: (at: number) => void;
}) {
  const { timeline, heard } = now;
  const current = timeline.lines[heard.index]?.chapter;
  const questions = askedRanges(now);
  const total =
    timeline.added >= 0.5
      ? `${clock(timeline.total)} (${clock(timeline.original)} + ${clock(timeline.added)})`
      : clock(timeline.total);
  return (
    <div className="chapters">
      <h2>Chapters</h2>
      <p className="quiet">Whole episode {total}</p>
      <ol className="list">
        {timeline.chapters.map((chapter) => {
          const times = chapterLengths(timeline.lines, chapter.number);
          const here = chapter.number === current;
          const asked = questions.filter(
            (range) => range.chapter === chapter.number,
          );
          return (
            <li
              className="chapter"
              key={chapter.number}
              aria-current={here ? "true" : undefined}
              aria-label={`${chapter.number}. ${chapter.title}`}
            >
              <div className="chapter-head">
                <div>
                  <b>
                    {chapter.number}. {chapter.title}
                  </b>
                  <p className="quiet">
                    {clock(chapter.at)} ·{" "}
                    {lengthLabel(times.original, times.added, times.length)}
                  </p>
                </div>
                <div className="row">
                  {here && <Tag tone="blue">You are here</Tag>}
                  <Button
                    aria-label={`Play chapter ${chapter.number}, ${chapter.title}`}
                    onClick={() => onPlay(chapter.at)}
                  >
                    Play
                  </Button>
                </div>
              </div>
              {asked.length > 0 && (
                <div className="chapter-questions">
                  {asked.map((range) => (
                    <Button
                      key={range.question.question_id}
                      aria-label={`Your question at ${clock(range.at)}, ${range.question.text}`}
                      onClick={() => onPlay(range.at + 0.01)}
                    >
                      {clock(range.at)} {range.question.text}
                    </Button>
                  ))}
                </div>
              )}
            </li>
          );
        })}
      </ol>
      {timeline.added >= 0.5 && (
        <p className="quiet">Times include your own questions.</p>
      )}
    </div>
  );
}

const STATES: Partial<Record<QuestionState, [string, TagTone]>> = {
  captured: ["Being prepared", "blue"],
  preparing: ["Being prepared", "blue"],
  inserted: ["Answered", "green"],
  not_covered: ["Not answered", "amber"],
  text_only: ["Text only", "amber"],
  failed: ["Failed", "red"],
};

const CAN_REMOVE: QuestionState[] = ["inserted", "text_only"];

/** The follow-up warning (BRN-006, ES-02 7.4). Shared with the question box. */
export function RemoveWarning({
  session,
  question,
  followups,
}: {
  session: Session;
  question: string;
  followups: number;
}) {
  const many = followups === 1 ? "follow-up" : "follow-ups";
  const box = useRef<HTMLDivElement>(null);
  // It can be far above the button that was pressed.
  useEffect(() => {
    box.current?.scrollIntoView?.({ block: "center" });
    box.current?.focus({ preventScroll: true });
  }, []);
  return (
    <div ref={box} tabIndex={-1}>
      <Alert>
        <div className="row">
          <Tag tone="amber">Remove</Tag>
          <b>Remove this question?</b>
        </div>
        <p>
          Its {followups} {many} will be removed too. The podcast goes back to
          how it was.
        </p>
        <div className="row">
          <Button
            variant="primary"
            onClick={() => void session.remove(question, true)}
          >
            Remove all
          </Button>
          <Button onClick={() => session.dismiss()}>Keep</Button>
        </div>
      </Alert>
    </div>
  );
}

function itemName(question: Question) {
  return question.parent_question_id
    ? `Follow-up: ${question.text}`
    : question.text;
}

/** Roots in the order they were asked, each followed by its own follow-ups. */
function inThreadOrder(questions: Question[]) {
  const shown = questions.filter((q) => STATES[q.state]);
  const seen = new Set<string>();
  const walk = (question: Question): Question[] => {
    seen.add(question.question_id);
    return [
      question,
      ...shown
        .filter((other) => other.parent_question_id === question.question_id)
        .flatMap(walk),
    ];
  };
  const roots = shown.filter((q) => !q.parent_question_id).flatMap(walk);
  return [...roots, ...shown.filter((q) => !seen.has(q.question_id))];
}

export function MyQuestions({
  session,
  now,
}: {
  session: Session;
  now: Snapshot;
}) {
  const { lines } = now.timeline;
  const asked = inThreadOrder(now.playlist.questions);
  const warning =
    now.notice?.kind === "remove" ? (
      <RemoveWarning
        session={session}
        question={now.notice.question}
        followups={now.notice.followups}
      />
    ) : null;
  if (asked.length === 0)
    return (
      <>
        <h2>My questions</h2>
        {warning}
        <p>
          Questions you ask appear here. The answers join your own copy of the
          episode.
        </p>
      </>
    );
  return (
    <>
      <h2>My questions</h2>
      {warning}
      <div className="list" role="list">
        {asked.map((question) => {
          const [state, tone] = STATES[question.state] ?? ["", "neutral"];
          const label =
            question.state === "inserted" && !now.playlist.made_from_documents
              ? "Example answer"
              : state;
          const inside = lines.find((l) => l.question === question.question_id);
          const place = findPosition(lines, question.anchor);
          const at = inside?.at ?? (place && lines[place.index]?.at);
          const id = question.question_id;
          const play = inside ? "Play answer" : "Go to this point";
          return (
            <div
              key={id}
              role="listitem"
              aria-label={itemName(question)}
              className={question.parent_question_id ? "followup" : undefined}
            >
              <div className="row">
                <span className="quiet">
                  {at !== null && at !== undefined && clock(at)}
                  {question.parent_question_id && ", follow-up"}
                </span>
                <Tag tone={tone}>{label}</Tag>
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
                  <Button
                    aria-label={`${play}, ${question.text}`}
                    onClick={() => {
                      session.seek(at + 0.01);
                      session.play();
                    }}
                  >
                    {play}
                  </Button>
                )}
                {["failed", "text_only"].includes(question.state) && (
                  <Button
                    aria-label={`Try again, ${question.text}`}
                    onClick={() => void session.retry(id, question.text)}
                  >
                    Try again
                  </Button>
                )}
                {CAN_REMOVE.includes(question.state) && (
                  <Button
                    aria-label={`Remove from my copy, ${question.text}`}
                    onClick={() => void session.remove(id)}
                  >
                    Remove from my copy
                  </Button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </>
  );
}
