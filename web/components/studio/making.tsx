"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import {
  failureInWords,
  long,
  minutes,
  plural,
  studio,
  type Making as State,
  type Need,
} from "@/lib/studio";
import { OutlineReview } from "./outline";
import {
  Alert,
  Dialog,
  LoadProblem,
  TestModel,
  useAct,
  useLoaded,
} from "./parts";
import { Words } from "./words";

const STEPS: Record<State["chapters"][number]["step"], [string, string]> = {
  waiting: ["Waiting", ""],
  writing: ["Being written", "blue"],
  speaking: ["Voices are being made", "blue"],
  done: ["Done", "green"],
  needs_you: ["Needs you", "amber"],
};

export function Making({ version }: { version: string }) {
  const found = useLoaded(
    () => studio.making(version),
    (now) =>
      now.status === "being_made" ||
      // The other chapters go on while a person is asked.
      (now.status === "needs_you" && now.step !== "outline"),
  );
  if (!found.value)
    return found.error ? (
      <LoadProblem
        what="This podcast could not load."
        error={found.error}
        onAgain={found.reload}
      />
    ) : (
      <p role="status">Loading</p>
    );
  const now = found.value;
  const planned = now.step === "outline" && now.status === "needs_you";
  return (
    <>
      <Head now={now} step={planned ? "Outline" : "Being made"} />
      {!!found.error && (
        <LoadProblem
          what="This page may be old."
          error={found.error}
          onAgain={found.reload}
        />
      )}
      {planned ? (
        <OutlineReview now={now} onChange={found.reload} />
      ) : (
        <Progress now={now} onChange={found.reload} />
      )}
    </>
  );
}

/** The top of every page about one podcast. */
export function Head({ now, step }: { now: State; step: string }) {
  return (
    <div className="stack tight podcast-head">
      <p className="quiet">
        <Link href="/studio">Studio</Link> · {step}
        {now.parts > 1 && ` · Part ${now.part} of ${now.parts}`}
        {now.number > 1 && ` · Version ${now.number}`}
      </p>
      <h1>{now.title}</h1>
      {now.title !== now.goal && <p className="quiet">Goal: {now.goal}</p>}
      {now.test_model && <TestModel />}
    </div>
  );
}

function Progress({
  now,
  onChange,
}: {
  now: State;
  onChange: () => Promise<void>;
}) {
  const id = now.episode_version_id;
  const router = useRouter();
  const { busy, problem, act } = useAct(onChange);
  const [deleting, setDeleting] = useState(false);
  const done = now.chapters.filter((one) => one.step === "done").length;
  const kept = now.chapters.length
    ? `${done} of ${plural(now.chapters.length, "chapter")} ${done === 1 ? "is" : "are"} finished and kept.`
    : "What was read is kept.";
  const button = (label: string, press: () => void, main = false) => (
    <button
      type="button"
      className={main ? "primary" : "button"}
      disabled={busy}
      onClick={press}
    >
      {label}
    </button>
  );
  const goOn = () => void act(() => studio.goOn(id));
  const { done: read, of } = now.claims_read;
  const working = now.status === "being_made" || now.status === "needs_you";

  return (
    <div className="stack">
      {now.status === "being_made" && (
        <section className="card stack" aria-live="polite">
          <h2>
            {now.step === "claims"
              ? of
                ? `Reading your documents: ${read} of ${plural(of, "part")}`
                : "Reading your documents"
              : now.step === "plan"
                ? "Planning the chapters"
                : now.step === "finish"
                  ? "Checking the whole podcast"
                  : `Making the chapters: ${done} of ${now.chapters.length} done`}
          </h2>
          {now.step === "claims" && of > 0 && (
            <div className="meter" aria-hidden>
              <i style={{ width: `${(read / of) * 100}%` }} />
            </div>
          )}
          <p className="quiet">
            You can leave this page. The work goes on, and this page keeps up
            with it.
          </p>
        </section>
      )}
      {now.status === "stopped" && (
        <section className="card stack">
          <h2>Stopped</h2>
          <p>{kept}</p>
          {now.mine && (
            <div className="row">
              {button("Continue", goOn, true)}
              {button("Delete", () => setDeleting(true))}
            </div>
          )}
        </section>
      )}
      {now.status === "failed" && (
        <section className="alert stack" role="alert">
          <b>
            {failureInWords(
              now.needs.find((one) => one.kind === "failed")?.why ?? "",
              now.host,
            )}
          </b>
          <p>{kept}</p>
          {now.mine && (
            <div className="row">
              {button("Continue", goOn, true)}
              {button("Delete", () => setDeleting(true))}
            </div>
          )}
        </section>
      )}
      {now.status === "ready" && (
        <section className="card stack">
          <h2>{now.published ? "Published" : "Ready to review"}</h2>
          <p>
            {long(now.duration_ms)}, {plural(now.chapters.length, "chapter")}.
          </p>
          <Notes now={now} />
          <div className="row">
            <Link
              className="primary"
              href={`/studio/${id}/${now.published ? "publish" : "script"}`}
            >
              {now.published ? "Open" : "Review"}
            </Link>
          </div>
        </section>
      )}
      {now.needs
        .filter((need) => need.kind !== "failed")
        .map((need) => (
          <NeedCard
            // By what it is about, so that typed text stays when another need is solved.
            key={`${need.kind} ${need.chapter} ${need.line}`}
            need={need}
            now={now}
            busy={busy}
            act={act}
            onChange={onChange}
          />
        ))}
      {!deleting && <Alert>{problem}</Alert>}
      {now.chapters.length > 0 && (
        <ol className="card chapter-steps" aria-label="Chapters">
          {now.chapters.map((one) => {
            const [label, colour] = STEPS[one.step];
            const still =
              !working && ["writing", "speaking"].includes(one.step);
            return (
              <li key={one.number}>
                <div>
                  <b>
                    {one.number}. {one.title}
                  </b>
                  <p className="quiet">
                    {one.duration_ms !== null
                      ? long(one.duration_ms)
                      : one.lines > 0 && plural(one.lines, "line")}
                  </p>
                </div>
                <div className="row">
                  <span className={`tag ${still ? "" : colour}`}>
                    {still ? "Not finished" : label}
                  </span>
                  {one.step === "done" && (
                    <Link
                      className="button"
                      href={`/studio/${id}/listen?chapter=${one.number}`}
                      aria-label={`Listen to chapter ${one.number}`}
                    >
                      Listen
                    </Link>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
      {working && now.mine && (
        <div className="row">
          {button("Stop", () => void act(() => studio.stop(id)))}
        </div>
      )}
      {deleting && (
        <Dialog title="Delete this podcast?" onClose={() => setDeleting(false)}>
          <p>It leaves Studio, and nobody can open it. Your documents stay.</p>
          <Alert>{problem}</Alert>
          <div className="row">
            <button
              type="button"
              className="button danger"
              disabled={busy}
              onClick={() =>
                void act(async () => {
                  await studio.deletePodcast(now.episode_id);
                  router.push("/studio");
                })
              }
            >
              Delete
            </button>
            {button("Keep", () => setDeleting(false))}
          </div>
        </Dialog>
      )}
    </div>
  );
}

/** What the creator should know, although nothing is wrong. */
export function Notes({ now }: { now: State }) {
  const said = (now.outline?.notes ?? []).map((note) => {
    const [got, wanted] = [note.minutes ?? 0, note.wanted ?? 0].map(Math.round);
    const notes: Record<string, string> = {
      lowered: `The documents hold enough for ${minutes(got!)}, not ${wanted}.`,
      raised: `The rules that must stay need ${minutes(got!)}, not ${wanted}.`,
      short: `The documents gave ${note.minutes} minutes, not ${note.wanted}.`,
      long: `It became ${note.minutes} minutes, not ${note.wanted}.`,
      misquoted: `The model misquoted this document often: ${note.document}.`,
      repeats: `${Math.round((note.share ?? 0) * 100)}% of the points are explained more than once.`,
    };
    return notes[note.code];
  });
  return (
    <>
      {said.map(
        (text, number) =>
          text && (
            <p className="quiet" key={number}>
              {text}
            </p>
          ),
      )}
    </>
  );
}

function NeedCard({
  need,
  now,
  busy,
  act,
  onChange,
}: {
  need: Need;
  now: State;
  busy: boolean;
  act: (what: () => Promise<unknown>) => Promise<boolean>;
  onChange: () => Promise<void>;
}) {
  const id = now.episode_version_id;
  const script = (label: string) => (
    <Link className="primary" href={`/studio/${id}/script?show=needs_you`}>
      {label}
    </Link>
  );
  const chapter = now.chapters.find((one) => one.number === need.chapter);
  if (need.kind === "words")
    return (
      <Words
        words={need.words ?? []}
        voice={now.voices.host_a ?? ""}
        onSaved={onChange}
      />
    );
  const cards: Record<string, [string, string, React.ReactNode]> = {
    line: [
      `${plural(need.count ?? 1, "line needs", "lines need")} you`,
      "A check refused what the model wrote, twice. The other lines go on.",
      script(need.count === 1 ? "Open the line" : "Open the lines"),
    ],
    claim: [
      `${plural(need.claims?.length ?? 1, "rule")} not said`,
      "Every rule has to be in the podcast. Edit a line so that it says the rule, with its source.",
      script("Open the script"),
    ],
    length: [
      `This is ${minutes(Math.ceil((need.minutes ?? 0) - (need.maximum ?? 0)))} too long`,
      "Cut some lines. The shortest that can go are marked in the script.",
      <Link
        key="cut"
        className="primary"
        href={`/studio/${id}/script?show=cuts`}
      >
        Choose what to cut
      </Link>,
    ],
    rules_do_not_fit: [
      "These documents hold more rules than fit",
      `The rules need ${minutes(need.minutes ?? 0)}, and there is enough text for ${need.maximum}. Choose fewer documents.`,
      <Link key="new" className="primary" href="/studio/new">
        Start again
      </Link>,
    ],
    model: [
      `The model would not work on chapter ${need.chapter}`,
      chapter?.title ?? "",
      <>
        <button
          type="button"
          className="primary"
          disabled={busy}
          onClick={() => void act(() => studio.goOn(id))}
        >
          Try again
        </button>
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() =>
            void act(() => studio.removeChapter(id, need.chapter ?? 0))
          }
        >
          Remove the chapter
        </button>
      </>,
    ],
  };
  const card = cards[need.kind];
  if (!card) return null;
  const [title, body, actions] = card;
  return (
    <section className="alert stack">
      <h2>{title}</h2>
      <p>{body}</p>
      {now.mine && <div className="row">{actions}</div>}
    </section>
  );
}
