"use client";

import Link from "next/link";
import { useRef, useState } from "react";

import { ApiError } from "@/lib/api";
import {
  FILE_PROBLEMS,
  plural,
  studio,
  type Podcast,
  type StudioDocument,
} from "@/lib/studio";
import {
  Alert,
  Dialog,
  LoadProblem,
  ModelNote,
  useAct,
  useLoaded,
} from "./parts";
import { SourceViewer } from "./source-viewer";

const KINDS = ".pdf,.docx,.pptx,.md,.markdown,.txt";
const STATES: Record<StudioDocument["state"], [string, string]> = {
  reading: ["Reading", "blue"],
  ready: ["Ready", "green"],
  part_read: ["Part read", "amber"],
  not_added: ["Not added", "red"],
};
const unit = (one: Pick<StudioDocument, "kind">) =>
  one.kind === "pptx" ? "slide" : "page";

type Sending = {
  key: string;
  name: string;
  share: number;
  problem: string;
  /** The document that this file was to replace. */
  replaces: string | null;
  stop: () => void;
};

export function Documents() {
  const found = useLoaded(
    () =>
      Promise.all([studio.collection(), studio.choices(), studio.podcasts()]),
    ([collection, , podcasts]) =>
      collection.documents.some(
        (one) => one.state === "reading" || one.newer?.state === "reading",
      ) || podcasts.some((one) => one.status === "being_made"),
  );
  const [sending, setSending] = useState<Sending[]>([]);
  const [over, setOver] = useState(false);
  const [viewed, setViewed] = useState<string | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  /** The document that gets a newer file. None adds a new document. */
  const newer = useRef<string | null>(null);

  if (!found.value)
    return found.error ? (
      <LoadProblem
        what="Your documents could not load."
        error={found.error}
        onAgain={found.reload}
      />
    ) : (
      <p role="status">Loading your documents</p>
    );
  const [collection, choices, podcasts] = found.value;
  const { documents } = collection;

  const send = (files: File[], replaces: string | null) => {
    for (const file of files) {
      const key = crypto.randomUUID();
      const control = new AbortController();
      const change = (more: Partial<Sending>) =>
        setSending((all) =>
          all.map((one) => (one.key === key ? { ...one, ...more } : one)),
        );
      const gone = () =>
        setSending((all) => all.filter((one) => one.key !== key));
      setSending((all) => [
        ...all,
        {
          key,
          name: file.name,
          share: 0,
          problem: "",
          replaces,
          stop: () => {
            control.abort();
            gone();
          },
        },
      ]);
      const how = [
        file,
        (share: number) => change({ share }),
        control.signal,
      ] as const;
      (replaces
        ? studio.replace(replaces, ...how)
        : studio.add(collection.id, ...how)
      ).then(
        async () => {
          await found.reload();
          gone();
        },
        (error: unknown) => {
          const code = error instanceof ApiError ? error.code : "";
          change({
            problem:
              FILE_PROBLEMS[code] ?? "The file was not added. Try again.",
          });
        },
      );
    }
  };
  const choose = (document: string | null) => {
    newer.current = document;
    if (!picker.current) return;
    picker.current.multiple = !document;
    picker.current.click();
  };
  const usable = documents.some((one) => one.usable);
  const empty = !documents.length && !sending.length;

  return (
    <>
      <div className="studio-head">
        <div>
          <p className="quiet">Studio</p>
          <h1>{collection.name}</h1>
        </div>
        {usable && choices.model.provider && (
          <Link className="primary" href="/studio/new">
            Make a podcast
          </Link>
        )}
      </div>
      <div className="stack">
        <ModelNote model={choices.model} />
        {!!found.error && (
          <LoadProblem
            what="This list may be old."
            error={found.error}
            onAgain={found.reload}
          />
        )}
        <section
          className={over ? "card drop over" : "card drop"}
          aria-label="Add documents"
          onDragOver={(event) => {
            event.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setOver(false);
            send([...event.dataTransfer.files], null);
          }}
        >
          <div>
            <h2>{empty ? "Add your first document" : "Add more documents"}</h2>
            <p className="quiet">
              PDF, Word, PowerPoint, Markdown or text, up to 50 MB each. On a
              computer you can also drop files here. Reading them sends nothing
              outside Citecast.
            </p>
          </div>
          <button
            type="button"
            className={empty ? "primary" : "button"}
            onClick={() => choose(null)}
          >
            Choose files
          </button>
          <input
            ref={picker}
            type="file"
            multiple
            accept={KINDS}
            hidden
            aria-label="Files to add"
            onChange={(event) => {
              send([...(event.target.files ?? [])], newer.current);
              event.target.value = "";
            }}
          />
        </section>
        {!empty && (
          <ul className="documents">
            {documents.map((one) => (
              <DocumentRow
                key={one.id}
                document={one}
                onChange={found.reload}
                onShow={() => setViewed(one.version_id)}
                onReplace={() => choose(one.id)}
              />
            ))}
            {sending.map((one) => (
              <li className="card" key={one.key}>
                <div className="between">
                  <h2>{one.name}</h2>
                  <span className={one.problem ? "tag red" : "tag blue"}>
                    {one.problem ? "Not added" : "Sending"}
                  </span>
                </div>
                {one.problem ? (
                  <p role="alert">{one.problem}</p>
                ) : (
                  <div
                    className="meter"
                    role="progressbar"
                    aria-label={`Sending ${one.name}`}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={Math.round(one.share * 100)}
                  >
                    <i style={{ width: `${one.share * 100}%` }} />
                  </div>
                )}
                <div className="row">
                  <button type="button" className="button" onClick={one.stop}>
                    {one.problem ? "Remove" : "Cancel"}
                  </button>
                  {one.problem && (
                    <button
                      type="button"
                      className="button"
                      onClick={() => {
                        one.stop();
                        choose(one.replaces);
                      }}
                    >
                      Try another file
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      <Podcasts podcasts={podcasts} onChange={found.reload} />
      {viewed && (
        <SourceViewer
          open={{ document: viewed }}
          onClose={() => setViewed(null)}
        />
      )}
    </>
  );
}

function DocumentRow({
  document: one,
  onChange,
  onShow,
  onReplace,
}: {
  document: StudioDocument;
  onChange: () => Promise<void>;
  onShow: () => void;
  onReplace: () => void;
}) {
  const { busy, problem, act } = useAct(onChange);
  const [missing, setMissing] = useState(false);
  /** The podcasts that would go with it, once they are known. */
  const [deleting, setDeleting] = useState<{ title: string }[] | null>(null);
  const [label, colour] = STATES[one.state];
  // The version whose missing pages are shown: a newer one that waits for a yes comes first.
  const part = [one.newer, one].find((each) => each?.state === "part_read");
  const gaps = part?.missing ?? [];
  const failed = one.state === "not_added";
  return (
    <li className="card">
      <div className="between">
        <h2>{one.name}</h2>
        <span className={`tag ${colour}`}>{label}</span>
      </div>
      {one.state === "reading" && (
        <p className="quiet" role="status">
          We are reading this file. You can leave this page.
        </p>
      )}
      {(one.state === "ready" || one.state === "part_read") && (
        <p className="quiet">
          {[
            one.pages && plural(one.pages, unit(one)),
            `${plural(one.usable_words ?? 0, "word")} we can use`,
            one.number > 1 && `version ${one.number}`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      {one.told_ai && (
        <p className="quiet">
          {one.told_ai.page
            ? `${one.kind === "pptx" ? "Slide" : "Page"} ${one.told_ai.page} has`
            : "This document has"}{" "}
          text that looks like instructions to an AI. It is used as ordinary
          text.
        </p>
      )}
      {one.newer && (
        <p role="status">
          {one.newer.state === "reading"
            ? "The newer file is being read."
            : one.newer.state === "not_added"
              ? `The newer file was not added. ${FILE_PROBLEMS[one.newer.problem ?? ""] ?? "It could not be read."}`
              : "The newer file is only partly read."}{" "}
          Podcasts still use version {one.number}.
        </p>
      )}
      {part && (
        <p>
          {gaps.length} of {plural(part.pages ?? 0, unit(part))} could not be
          read.{" "}
          {part.confirmed
            ? "You chose to use the document without them."
            : "Look at what is missing before you use it."}
        </p>
      )}
      {part && missing && (
        <ul className="missing">
          {gaps.map((gap) => (
            <li key={gap.page}>
              {gap.why === "picture_only"
                ? `${unit(part) === "slide" ? "Slide" : "Page"} ${gap.page} is a picture. We cannot read text in pictures yet.`
                : `${unit(part) === "slide" ? "Slide" : "Page"} ${gap.page} could not be read.`}
            </li>
          ))}
        </ul>
      )}
      {failed && (
        <p>
          {FILE_PROBLEMS[one.problem ?? ""] ?? "This file could not be read."}
        </p>
      )}
      <Alert>{problem}</Alert>
      <div className="row">
        {part && !missing && (
          <button
            type="button"
            className="button"
            onClick={() => setMissing(true)}
          >
            See what is missing
          </button>
        )}
        {part && missing && !part.confirmed && (
          <button
            type="button"
            className="primary"
            disabled={busy}
            onClick={() => void act(() => studio.confirm(part.version_id))}
          >
            Use it without them
          </button>
        )}
        {(one.state === "ready" || one.state === "part_read") && (
          <button type="button" className="button" onClick={onShow}>
            Show text
          </button>
        )}
        {one.state !== "reading" && (
          <button type="button" className="button" onClick={onReplace}>
            {failed ? "Try another file" : "Replace"}
          </button>
        )}
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() =>
            void act(async () => setDeleting(await studio.uses(one.id)))
          }
        >
          {failed ? "Remove" : "Delete"}
        </button>
      </div>
      {deleting && (
        <Dialog title={`Delete ${one.name}?`} onClose={() => setDeleting(null)}>
          {deleting.length ? (
            <>
              <p>
                {deleting.length === 1
                  ? "1 podcast uses this document. It will be withdrawn, and nobody can play it."
                  : `${deleting.length} podcasts use this document. They will be withdrawn, and nobody can play them.`}
              </p>
              <ul>
                {deleting.map((podcast, number) => (
                  <li key={number}>{podcast.title}</li>
                ))}
              </ul>
              <p className="quiet">
                The scripts of withdrawn podcasts stay in the database, closed
                to everyone.
              </p>
            </>
          ) : (
            <p>Delete this document and its text?</p>
          )}
          <div className="row">
            <button
              type="button"
              className="button danger"
              disabled={busy}
              onClick={() => {
                setDeleting(null);
                void act(() => studio.deleteDocument(one.id));
              }}
            >
              {deleting.length ? "Delete and withdraw" : "Delete"}
            </button>
            <button
              type="button"
              className="button"
              onClick={() => setDeleting(null)}
            >
              Keep
            </button>
          </div>
        </Dialog>
      )}
    </li>
  );
}

function stateOf(one: Podcast): [string, string] {
  if (one.withdrawn_at) return ["Withdrawn", ""];
  if (one.published_at) return ["Published", "green"];
  if (one.step === "outline" && one.status === "needs_you")
    return ["Outline ready", "amber"];
  const states: Record<Podcast["status"], [string, string]> = {
    draft: ["Draft", ""],
    being_made: ["Being made", "blue"],
    needs_you: ["Needs you", "amber"],
    stopped: ["Stopped", ""],
    failed: ["Failed", "red"],
    ready: ["Ready to review", "green"],
  };
  return states[one.status];
}

function Podcasts({
  podcasts,
  onChange,
}: {
  podcasts: Podcast[];
  onChange: () => Promise<void>;
}) {
  const { busy, problem, act } = useAct(onChange);
  const list = (title: string, some: Podcast[]) =>
    some.length > 0 && (
      <section className="stack podcasts" aria-label={title}>
        <h2>{title}</h2>
        {some.map((one) => {
          const [label, colour] = stateOf(one);
          const page = !one.mine
            ? "/script"
            : one.published_at
              ? "/publish"
              : "";
          return (
            <div className="card episode" key={one.episode_version_id}>
              <div>
                <h3>{one.title}</h3>
                <p className="quiet">
                  {[
                    one.parts > 1 && `Part ${one.part} of ${one.parts}`,
                    one.number > 1 && `Version ${one.number}`,
                    !one.mine && `Made by ${one.owner}`,
                    one.source_updated && "Source updated",
                    one.label,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              </div>
              <div className="row">
                <span className={`tag ${colour}`}>{label}</span>
                {one.withdrawn_at ? (
                  one.withdrawn_why === "document_deleted" ? (
                    <span className="quiet">Its document was deleted</span>
                  ) : (
                    <button
                      type="button"
                      className="button"
                      disabled={busy}
                      aria-label={`Publish ${one.title} again`}
                      onClick={() =>
                        void act(() => studio.restore(one.episode_id))
                      }
                    >
                      Publish again
                    </button>
                  )
                ) : (
                  <Link
                    className="button"
                    href={`/studio/${one.episode_version_id}${page}`}
                    aria-label={`Open ${one.title}${one.number > 1 ? `, version ${one.number}` : ""}`}
                  >
                    Open
                  </Link>
                )}
              </div>
            </div>
          );
        })}
      </section>
    );
  return (
    <>
      <Alert>{problem}</Alert>
      {list(
        "To review",
        podcasts.filter((one) => !one.mine),
      )}
      {list(
        "Your podcasts",
        podcasts.filter((one) => one.mine),
      )}
    </>
  );
}
