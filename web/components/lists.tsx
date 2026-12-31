"use client";

import type { Session, Snapshot } from "@/lib/session";
import { clock, findPosition, type Line } from "@/lib/timeline";
import type { QuestionState } from "@/lib/types";

import { askedRanges } from "./transport";
import { Button, Tag, type TagTone } from "./ui";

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
          const [state, tone] = STATES[question.state] ?? ["", "neutral"];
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
                <Tag tone={tone}>{label}</Tag>
              </div>
              <p className="question">{question.text}</p>
              {question.result.text && <p>{question.result.text}</p>}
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
