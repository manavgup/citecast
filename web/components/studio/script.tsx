"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";

import {
  plural,
  problemInWords,
  studio,
  type Hit,
  type Making,
  type Script,
  type ScriptLine,
  type Sentence,
} from "@/lib/studio";
import { SPEAKERS } from "@/components/transcript";
import { Head } from "./making";
import {
  Alert,
  Dialog,
  LoadProblem,
  PassageCard,
  place,
  useAct,
  useLoaded,
  useSound,
} from "./parts";
import { SourceViewer } from "./source-viewer";
import { Words } from "./words";

const FILTERS = {
  all: "All",
  needs_you: "Needs you",
  look_at_this: "Look at this",
  open: "Not approved",
  cuts: "Can be cut",
} as const;
const WIDE = "(min-width: 761px)";
const watchWidth = (changed: () => void) => {
  const query = window.matchMedia(WIDE);
  query.addEventListener("change", changed);
  return () => query.removeEventListener("change", changed);
};
/** The chosen line is beside the script on a desktop, and under its line on a phone. */
const useWide = () =>
  useSyncExternalStore(
    watchWidth,
    () => window.matchMedia(WIDE).matches,
    () => true,
  );

type Filter = keyof typeof FILTERS;

const said = (sentences: Sentence[]) =>
  sentences.map((one) => one.text).join(" ");
const waits = (line: ScriptLine) => line.factual && line.state !== "approved";

/** One rule for the button and for the key A. */
const canApprove = (line: ScriptLine) =>
  waits(line) && line.state !== "needs_you" && !line.edit;
/** And one for "Edit" and the key E. A line that is being checked waits for its result. */
const canEdit = (line: ScriptLine, now: Making) =>
  !line.fixed && !now.published && line.edit?.state !== "checking";
/** What "the rest" of a chapter means here and in the API. */
const isRest = (line: ScriptLine) =>
  line.factual && line.state === "checked" && !line.edit;

function tagOf(line: ScriptLine): [string, string] {
  if (line.edit?.state === "checking") return ["Checking", "blue"];
  if (line.state === "needs_you" || line.edit) return ["Needs you", "amber"];
  if (line.fixed) return ["Always the first line", ""];
  if (!line.factual) return ["Link, no facts", ""];
  if (line.state === "approved") return ["Approved", "green"];
  if (line.state === "look_at_this") return ["Look at this", "amber"];
  return ["Checked", "blue"];
}

export function ScriptReview({ version }: { version: string }) {
  const found = useLoaded(
    () => Promise.all([studio.making(version), studio.script(version)]),
    ([now, script]) =>
      now.status === "being_made" ||
      (now.status === "needs_you" &&
        now.chapters.some((one) =>
          ["writing", "speaking"].includes(one.step),
        )) ||
      script.chapters.some((one) =>
        one.lines.some((line) => line.edit?.state === "checking"),
      ),
  );
  if (!found.value)
    return found.error ? (
      <LoadProblem
        what="The script could not load."
        error={found.error}
        onAgain={found.reload}
      />
    ) : (
      <p role="status">Loading the script</p>
    );
  return (
    <Review
      now={found.value[0]}
      script={found.value[1]}
      onChange={found.reload}
    />
  );
}

function Review({
  now,
  script,
  onChange,
}: {
  now: Making;
  script: Script;
  onChange: () => Promise<void>;
}) {
  const id = now.episode_version_id;
  const router = useRouter();
  const asked = useSearchParams().get("show") ?? "all";
  const [filter, setFilter] = useState<Filter>(
    asked in FILTERS ? (asked as Filter) : "all",
  );
  /** By segment, which stays the same when the words of a line change. */
  const [chosen, setChosen] = useState<string | null>(null);
  /** What is typed, by segment. It is here, so that nothing on the page can lose it. */
  const [drafts, setDrafts] = useState<Partial<Record<string, Sentence[]>>>({});
  const [source, setSource] = useState<string | null>(null);
  const { busy, problem, act } = useAct(onChange);
  const sound = useSound();
  const wide = useWide();
  // A reviewer decides alone, whatever the owner has approved.
  const given = script.approvals.script;
  const settled =
    !!given &&
    (now.mine ||
      now.people.some(
        (one) => one.role === "reviewer" && one.name === given.by,
      ));

  const lines = script.chapters.flatMap((one) => one.lines);
  const factual = lines.filter((line) => line.factual);
  const approved = factual.filter((line) => line.state === "approved");
  const cuts = now.needs.find((need) => need.kind === "length")?.cuts ?? [];
  const inFilter = (line: ScriptLine, by: Filter) =>
    by === "all" ||
    (by === "needs_you" && (line.state === "needs_you" || !!line.edit)) ||
    (by === "look_at_this" && line.state === "look_at_this") ||
    (by === "open" && waits(line)) ||
    (by === "cuts" && cuts.includes(line.id));
  const shown = (line: ScriptLine) =>
    inFilter(line, filter) || line.segment === chosen;
  const line = lines.find((one) => one.segment === chosen);
  const setDraft = (segment: string, text?: Sentence[]) =>
    setDrafts((all) => ({ ...all, [segment]: text }));
  const words = now.needs.flatMap((need) =>
    need.kind === "words" ? (need.words ?? []) : [],
  );
  const clean = !lines.some(
    (one) =>
      one.state === "needs_you" || one.state === "look_at_this" || one.edit,
  );
  const ready = now.status === "ready" && !now.published;
  const done = approved.length === factual.length;
  const alone = now.mine && !now.people.length;

  const approve = (one: ScriptLine) =>
    void act(() => studio.approveLine(id, one.id));

  // Down and Up move between lines, A approves and E edits. Nothing happens while typing.
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      const on = event.target as HTMLElement;
      if (
        (line && drafts[line.segment]) ||
        on.closest("input, textarea, select, dialog, [data-keys]") ||
        event.ctrlKey ||
        event.metaKey ||
        event.altKey
      )
        return;
      const list = [...document.querySelectorAll<HTMLElement>("[data-line]")];
      const at = list.findIndex((one) => one.dataset.line === chosen);
      const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      if (step) {
        const next = list[at < 0 ? 0 : at + step];
        if (!next) return;
        event.preventDefault();
        setChosen(next.dataset.line ?? null);
        next.querySelector("button")?.focus({ preventScroll: true });
        next.scrollIntoView({ block: "center" });
      } else if (event.key === "a" && line && canApprove(line)) {
        if (!busy) approve(line);
      } else if (event.key === "e" && line && canEdit(line, now)) {
        event.preventDefault();
        setDraft(line.segment, line.edit?.sentences ?? line.sentences);
      }
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  });

  const allAndListen = () =>
    act(async () => {
      for (const one of script.chapters) {
        const rest = one.lines.filter(isRest).map((line) => line.id);
        if (rest.length) await studio.approveChapter(id, one.number, rest);
      }
      await studio.approve(id, "script", script.hashes.script!);
      await studio.publish(id, "me", script.hashes.publication_me!);
      router.push(`/listen/${id}`);
    });

  const panel = line && (
    <LinePanel
      key={line.segment}
      line={line}
      now={now}
      script={script}
      busy={busy}
      draft={drafts[line.segment]}
      onDraft={(text) => setDraft(line.segment, text)}
      onSaved={(text) =>
        // Unless more was typed meanwhile.
        setDrafts((all) =>
          all[line.segment] === text
            ? { ...all, [line.segment]: undefined }
            : all,
        )
      }
      act={act}
      onSource={setSource}
      onApprove={() => approve(line)}
      onClose={() => setChosen(null)}
      problem={problem}
    />
  );

  return (
    <div className="stack">
      <Head now={now} step="Script" />
      <div className="review-bar">
        <p>
          <b>
            {approved.length} of {plural(factual.length, "line")} approved
          </b>
        </p>
        <div className="filters" role="group" aria-label="Which lines">
          {(Object.keys(FILTERS) as Filter[])
            .filter((one) => one !== "cuts" || cuts.length)
            .map((one) => (
              <button
                key={one}
                type="button"
                className="button"
                aria-pressed={filter === one}
                onClick={() => setFilter(one)}
              >
                {FILTERS[one]}
                {one !== "all" &&
                  ` ${lines.filter((l) => inFilter(l, one)).length}`}
              </button>
            ))}
        </div>
      </div>
      {words.length > 0 && (
        <Words
          words={[...new Set(words)]}
          voice={now.voices.host_a ?? ""}
          onSaved={onChange}
        />
      )}
      {ready && alone && clean && !done && filter === "all" && (
        <section className="card stack tight">
          <p>
            You approve the script and publish it for yourself. Nobody else has
            checked it.
          </p>
          <div className="row">
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={() => void allAndListen()}
            >
              Approve all and listen
            </button>
          </div>
        </section>
      )}
      {!line && <Alert>{problem}</Alert>}
      <div className={line ? "script with-panel" : "script"}>
        <div className="stack">
          {script.chapters.map((chapter) => {
            const some = chapter.lines.filter(shown);
            if (filter !== "all" && !some.length) return null;
            const rest = chapter.lines.filter(isRest);
            // Nobody approves a line that the filter hides.
            const allSeen = rest.every((one) => some.includes(one));
            return (
              <section
                key={chapter.number}
                className="card stack tight"
                aria-label={`Chapter ${chapter.number}`}
              >
                <h2>
                  {chapter.number}. {chapter.title}
                </h2>
                {!chapter.lines.length && (
                  <p className="quiet">Not written yet</p>
                )}
                {some.map((one) => {
                  const [label, colour] = tagOf(one);
                  const { render } = one;
                  return (
                    <div
                      key={one.segment}
                      className={
                        one.segment === chosen
                          ? "script-line on"
                          : "script-line"
                      }
                      data-line={one.segment}
                    >
                      <button
                        type="button"
                        className="open-line"
                        aria-expanded={one.segment === chosen}
                        onClick={() =>
                          setChosen(one.segment === chosen ? null : one.segment)
                        }
                      >
                        <span className="quiet">
                          {SPEAKERS[one.speaker_id] ?? one.speaker_id}
                        </span>
                        <span>{said(one.sentences)}</span>
                      </button>
                      <div className="row">
                        <span className={`tag ${colour}`}>{label}</span>
                        {render && (
                          <button
                            type="button"
                            className="plain link"
                            aria-label={
                              sound.heard === one.id
                                ? "Stop"
                                : `Listen to: ${said(one.sentences).slice(0, 60)}`
                            }
                            onClick={() => sound.toggle(one.id, render.url)}
                          >
                            {sound.heard === one.id ? "Stop" : "Listen"}
                          </button>
                        )}
                      </div>
                      {!wide && one.segment === chosen && panel}
                    </div>
                  );
                })}
                {rest.length > 1 && allSeen && (
                  <div className="row">
                    <button
                      type="button"
                      className="button"
                      disabled={busy}
                      onClick={() =>
                        void act(() =>
                          studio.approveChapter(
                            id,
                            chapter.number,
                            rest.map((one) => one.id),
                          ),
                        )
                      }
                    >
                      Approve the rest of this chapter
                    </button>
                  </div>
                )}
                {chapter.cut.length > 0 && filter === "all" && (
                  <details>
                    <summary>
                      {plural(chapter.cut.length, "line was", "lines were")} cut
                    </summary>
                    <ul className="points">
                      {chapter.cut.map((one) => (
                        <li key={one.id}>
                          {said(one.sentences)}{" "}
                          <span className="quiet">
                            {one.cut_by
                              ? `Cut by ${one.cut_by}`
                              : "Cut by the checks"}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </section>
            );
          })}
          {filter !== "all" && !lines.some(shown) && (
            <p className="card">No lines here.</p>
          )}
        </div>
        {wide && panel}
      </div>
      <div className="actions">
        <Link className="button" href={now.mine ? `/studio/${id}` : "/studio"}>
          Back
        </Link>
        {settled ? (
          <Link className="primary" href={`/studio/${id}/publish`}>
            {now.mine ? "Go to publication" : "Done"}
          </Link>
        ) : (
          <>
            <button
              type="button"
              className="primary"
              disabled={busy || !done || now.status !== "ready"}
              onClick={() =>
                void act(async () => {
                  await studio.approve(id, "script", script.hashes.script!);
                  router.push(`/studio/${id}/publish`);
                })
              }
            >
              Approve the script
            </button>
            {(!done || now.status !== "ready") && (
              <p className="quiet">
                {done
                  ? "The podcast is not finished yet."
                  : `${plural(factual.length - approved.length, "line")} still to approve`}
              </p>
            )}
          </>
        )}
      </div>
      {source && (
        <SourceViewer
          open={{ quote: source }}
          onClose={() => setSource(null)}
        />
      )}
    </div>
  );
}

function LinePanel({
  line,
  now,
  script,
  busy,
  draft,
  onDraft,
  onSaved,
  act,
  onSource,
  onApprove,
  onClose,
  problem,
}: {
  line: ScriptLine;
  now: Making;
  script: Script;
  busy: boolean;
  /** What is typed. Without it, the line is only shown. */
  draft: Sentence[] | undefined;
  onDraft: (text?: Sentence[]) => void;
  onSaved: (text?: Sentence[]) => void;
  act: (what: () => Promise<unknown>) => Promise<boolean>;
  onSource: (quote: string) => void;
  onApprove: () => void;
  onClose: () => void;
  problem: string;
}) {
  const id = now.episode_version_id;
  const { edit } = line;
  const text = draft ?? [];
  const editing = !!draft;
  const [changing, setChanging] = useState<number | null>(null);
  const [asking, setAsking] = useState<"cut" | "overrule" | null>(null);
  const [why, setWhy] = useState("");
  // The words that a decision is about: those the person wrote, or those that play.
  const newest = edit?.id ?? line.id;
  const problems = edit ? edit.problems : line.problems;
  const suggestion = edit ? edit.suggestion : line.suggestion;
  const quotes = [...new Set(line.sentences.flatMap((one) => one.citations))];
  const conditions = line.claims.flatMap(
    (claim) => script.claims[claim]?.conditions ?? [],
  );
  const rule = line.claims.some((claim) => script.claims[claim]?.must_keep);
  const canChange = !line.fixed && !now.published;
  const canOverrule =
    problems.length > 0 &&
    problems.every((one) => ["support", "name"].includes(one.code));
  const save = (sentences: Sentence[]) =>
    void act(async () => {
      await studio.edit(id, newest, sentences);
      onSaved(draft);
    });
  const checking = edit?.state === "checking";

  return (
    <div
      className="line-panel stack"
      aria-label="The chosen line"
      role="region"
    >
      <div className="between">
        <h3>{editing ? "Edit the line" : "The chosen line"}</h3>
        <button type="button" className="plain" onClick={onClose}>
          Close
        </button>
      </div>
      {checking && (
        <p role="status">
          Checking this line. The old one plays until the new one passes.
        </p>
      )}
      {problems.length > 0 && (
        <div className="alert stack tight">
          {edit && !editing && <p>You wrote: “{said(edit.sentences)}”</p>}
          {problems.map((one, number) => (
            <p key={number}>{problemInWords(one)}</p>
          ))}
        </div>
      )}
      {line.state === "look_at_this" &&
        line.warnings.map((one, number) => (
          <p className="warning" key={number}>
            {problemInWords(one)}
          </p>
        ))}
      {line.overruled.map((one) => (
        <p className="quiet" key={one.by}>
          {one.by} says that the source supports this: {one.why}
        </p>
      ))}
      {!editing && suggestion && !checking && canChange && (
        <div className="stack tight">
          <p>
            <b>A wording that passes:</b> “{said(suggestion)}”
          </p>
          <div className="row">
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => save(suggestion)}
            >
              Use this wording
            </button>
          </div>
        </div>
      )}
      {editing ? (
        <form
          className="stack"
          onSubmit={(event) => {
            event.preventDefault();
            save(text.filter((one) => one.text.trim()));
          }}
        >
          {text.map((one, number) => (
            <div className="stack tight" key={number}>
              <label className="stack tight">
                <span>Sentence {number + 1}</span>
                <textarea
                  aria-label={`Sentence ${number + 1}`}
                  className="field"
                  rows={3}
                  maxLength={1000}
                  value={one.text}
                  onChange={(event) =>
                    onDraft(
                      text.map((other) =>
                        other === one
                          ? { ...one, text: event.target.value }
                          : other,
                      ),
                    )
                  }
                />
              </label>
              <p className="quiet">
                {one.citations.length
                  ? `Source: ${[
                      ...new Set(
                        one.citations.map((quote) =>
                          script.passages[quote]
                            ? place(script.passages[quote])
                            : "the passage you picked",
                        ),
                      ),
                    ].join("; ")}`
                  : "No source, so it can state no fact."}
              </p>
              {changing === number ? (
                <SourceSearch
                  version={id}
                  start={one.text}
                  onPick={(passage) => {
                    onDraft(
                      text.map((other) =>
                        other === one
                          ? { ...one, citations: [passage] }
                          : other,
                      ),
                    );
                    setChanging(null);
                  }}
                />
              ) : (
                <div className="row">
                  <button
                    type="button"
                    className="plain link"
                    aria-label={`Change the source of sentence ${number + 1}`}
                    onClick={() => setChanging(number)}
                  >
                    Change source
                  </button>
                </div>
              )}
            </div>
          ))}
          <Alert>{problem}</Alert>
          <div className="row">
            <button
              className="primary"
              disabled={busy || !text.some((one) => one.text.trim())}
            >
              Save and check
            </button>
            <button type="button" className="button" onClick={() => onDraft()}>
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <>
          {quotes.map(
            (quote) =>
              script.passages[quote] && (
                <PassageCard
                  key={quote}
                  passage={script.passages[quote]}
                  onOpen={onSource}
                />
              ),
          )}
          {conditions.length > 0 && (
            <div>
              <b>Said with its conditions</b>
              <ul className="points">
                {[...new Set(conditions)].map((one) => (
                  <li key={one}>{one}</li>
                ))}
              </ul>
            </div>
          )}
          {rule && (
            <p className="quiet">This line states a rule that must stay.</p>
          )}
          {!line.factual && !line.fixed && (
            <p className="quiet">
              This line only connects others. It states no fact and needs no
              approval.
            </p>
          )}
          {line.fixed && (
            <p className="quiet">
              Every episode starts with this line. It cannot be changed.
            </p>
          )}
          <Alert>{problem}</Alert>
          {!checking && (
            <div className="row">
              {canApprove(line) && (
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={onApprove}
                >
                  Approve
                </button>
              )}
              {canChange && (
                <>
                  <button
                    type="button"
                    className={
                      line.state === "needs_you" ? "primary" : "button"
                    }
                    onClick={() => onDraft(edit?.sentences ?? line.sentences)}
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    className="button"
                    disabled={busy}
                    onClick={() => setAsking("cut")}
                  >
                    Cut
                  </button>
                  {canOverrule && (
                    <button
                      type="button"
                      className="button"
                      disabled={busy}
                      onClick={() => setAsking("overrule")}
                    >
                      The source does support this
                    </button>
                  )}
                </>
              )}
            </div>
          )}
        </>
      )}
      {asking && (
        <Dialog
          title={
            asking === "cut" ? "Cut this line?" : "The source does support this"
          }
          onClose={() => setAsking(null)}
        >
          {asking === "cut" ? (
            <p>
              It leaves the podcast. You cannot put it back in this version.
            </p>
          ) : (
            <label className="stack tight">
              Why? Your name and reason are kept with the line.
              <textarea
                className="field"
                rows={3}
                maxLength={1000}
                value={why}
                onChange={(event) => setWhy(event.target.value)}
              />
            </label>
          )}
          <div className="row">
            <button
              type="button"
              className={asking === "cut" ? "button danger" : "primary"}
              disabled={busy || (asking === "overrule" && !why.trim())}
              onClick={() => {
                setAsking(null);
                void act(() =>
                  asking === "cut"
                    ? studio.cut(id, newest)
                    : studio.overrule(id, newest, why.trim()),
                );
              }}
            >
              {asking === "cut" ? "Cut the line" : "Save"}
            </button>
            <button
              type="button"
              className="button"
              onClick={() => setAsking(null)}
            >
              Keep it as it is
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}

/** Another passage, only from the documents of this podcast. */
function SourceSearch({
  version,
  start,
  onPick,
}: {
  version: string;
  start: string;
  onPick: (passage: string) => void;
}) {
  const [text, setText] = useState(start);
  const [hits, setHits] = useState<Hit[] | null>(null);
  const { busy, problem, act } = useAct();
  const search = () =>
    void act(async () => setHits(await studio.search(version, text.trim())));
  return (
    <div className="stack tight passage">
      <div className="row">
        <input
          className="field grow"
          aria-label="Search the documents"
          value={text}
          maxLength={1000}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== "Enter") return;
            event.preventDefault();
            search();
          }}
        />
        <button
          type="button"
          className="button"
          disabled={busy || !text.trim()}
          onClick={search}
        >
          Search
        </button>
      </div>
      <Alert>{problem}</Alert>
      {hits?.length === 0 && <p>Nothing found.</p>}
      {hits?.slice(0, 5).map((hit) => (
        <button
          key={hit.id}
          type="button"
          className="hit"
          onClick={() => onPick(hit.id)}
        >
          <span className="quiet">
            {place({
              source: hit.document,
              page: hit.page,
              heading: hit.heading ?? "",
            })}
          </span>
          {hit.text.slice(0, 240)}
        </button>
      ))}
    </div>
  );
}
