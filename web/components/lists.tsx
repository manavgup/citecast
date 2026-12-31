"use client";

import type { Session, Snapshot } from "@/lib/session";
import { clock, findPosition } from "@/lib/timeline";
import type { Question, QuestionState } from "@/lib/types";

import { Alert, Button, Tag, type TagTone } from "./ui";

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
      <p className="quiet">Times include your own questions.</p>
    </>
  );
}

const STATES: Partial<Record<QuestionState, [string, TagTone]>> = {
  captured: ["Being prepared", "blue"],
  preparing: ["Being prepared", "blue"],
  inserted: ["Example answer", "green"],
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
  return (
    <Alert>
      <div className="row">
        <Tag tone="amber">Remove</Tag>
        <b>Remove this question?</b>
      </div>
      <p>
        Its {followups} {many} will be removed too. The podcast goes back to how
        it was.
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
          const [label, tone] = STATES[question.state] ?? ["", "neutral"];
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
