"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { long, plural, studio, type Making, type Script } from "@/lib/studio";
import { Head, Notes } from "./making";
import { Alert, Dialog, LoadProblem, useAct, useLoaded } from "./parts";

const PRIVATE = "Approved by the person who made it. Not expert-reviewed.";
const names = (text: string) => [
  ...new Set(
    text
      .split(/[\s,;]+/)
      .map((name) => name.trim())
      .filter(Boolean),
  ),
];

export function Publish({ version }: { version: string }) {
  const found = useLoaded(
    () => Promise.all([studio.making(version), studio.script(version)]),
    // Someone else may be reviewing it now.
    ([now]) =>
      now.people.length > 0 && now.approvals.publication?.audience !== "shared",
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
  return (
    <Publication
      now={found.value[0]}
      script={found.value[1]}
      onChange={found.reload}
    />
  );
}

function Publication({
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
  const { busy, problem, act } = useAct(onChange);
  const having = (role: string) =>
    now.people.filter((one) => one.role === role).map((one) => one.name);
  const [shared, setShared] = useState(now.people.length > 0);
  const [reviewer, setReviewer] = useState(having("reviewer").join(", "));
  const [listeners, setListeners] = useState(having("listener").join(", "));
  const [asking, setAsking] = useState<"withdraw" | "version" | null>(null);
  const { script: scriptApproval, publication } = now.approvals;
  const reviewed =
    !!scriptApproval && having("reviewer").includes(scriptApproval.by);
  const out = now.published && publication?.audience === "shared";
  const people = Object.fromEntries([
    ...names(listeners).map((name) => [name, "listener"] as const),
    ...names(reviewer).map((name) => [name, "reviewer"] as const),
  ]);
  const saved = Object.fromEntries(
    now.people.map((one) => [one.name, one.role]),
  );
  const changed =
    JSON.stringify(Object.entries(people).sort()) !==
    JSON.stringify(Object.entries(saved).sort());
  const save = () => studio.people(now.episode_id, people);
  const facts = script.chapters
    .flatMap((one) => one.lines)
    .filter((line) => line.factual);
  const approvedBy = (name: string) =>
    facts.filter((line) => line.approved_by.includes(name)).length;
  /** A reviewer can open and hear it too, so "only me" means that nobody else has a role. */
  const removeAll = async () => {
    await studio.people(now.episode_id, {});
    setReviewer("");
    setListeners("");
  };
  const publish = (audience: "me" | "shared") =>
    void act(async () => {
      if (audience === "me" && now.people.length) await removeAll();
      await studio.publish(
        id,
        audience,
        now.hashes[`publication_${audience}`]!,
      );
    });
  const today = new Date().toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });

  const sharing = (
    <div className="stack">
      <label className="stack tight">
        <b>Who reviews it?</b>
        <input
          className="field"
          value={reviewer}
          placeholder="The name they sign in with"
          autoCapitalize="none"
          onChange={(event) => setReviewer(event.target.value)}
        />
        <span className="quiet">
          Someone else has to approve the script before others can hear it.
        </span>
      </label>
      <label className="stack tight">
        <b>Who can hear it?</b>
        <input
          className="field"
          value={listeners}
          placeholder="Names, with commas between them"
          autoCapitalize="none"
          onChange={(event) => setListeners(event.target.value)}
        />
        <span className="quiet">
          These people will hear it, ask questions about it, and be able to read
          the documents behind it.
        </span>
      </label>
      {changed && (
        <div className="row">
          <button
            type="button"
            className="button"
            disabled={busy || (!now.people.length && !names(reviewer).length)}
            onClick={() => void act(save)}
          >
            {now.people.length ? "Save the names" : "Ask for a review"}
          </button>
        </div>
      )}
      {!changed &&
        !reviewed &&
        having("reviewer").map((name) => (
          <p key={name} role="status">
            Waiting for {name} to review. {approvedBy(name)} of{" "}
            {plural(facts.length, "line")} approved.
          </p>
        ))}
    </div>
  );

  if (!now.mine)
    return (
      <div className="stack">
        <Head now={now} step="Review" />
        <section className="card stack">
          <h2>
            {scriptApproval
              ? `The script was approved by ${scriptApproval.by}`
              : "The script is not approved yet"}
          </h2>
          <p>
            {now.published
              ? "The podcast is published."
              : "The person who made it can publish it once a reviewer has approved the script."}
          </p>
          <div className="row">
            <Link className="button" href={`/studio/${id}/script`}>
              Open the script
            </Link>
            {now.published && (
              <Link className="primary" href={`/listen/${id}`}>
                Listen
              </Link>
            )}
          </div>
        </section>
      </div>
    );

  return (
    <div className="stack">
      <Head now={now} step="Publication" />
      {now.published && (
        <section className="card stack">
          <div className="row">
            <h2>Published as version {now.number}</h2>
            <span className="tag green">
              {out
                ? "Shared"
                : having("reviewer").length
                  ? "Only you and the reviewer can hear it"
                  : "Only you can hear it"}
            </span>
          </div>
          <p className="quiet">{now.label}</p>
          <div className="row">
            <Link className="primary" href={`/listen/${id}`}>
              Listen
            </Link>
            <button
              type="button"
              className="button"
              onClick={() => setAsking("version")}
            >
              Make a new version
            </button>
            <button
              type="button"
              className="button"
              onClick={() => setAsking("withdraw")}
            >
              Withdraw
            </button>
          </div>
        </section>
      )}
      {!now.published && (
        <section className="card stack tight">
          <h2>Before you publish</h2>
          <p>
            {long(now.duration_ms)}, {plural(now.chapters.length, "chapter")},
            from {now.documents.map((one) => one.name).join(", ")}
          </p>
          <Notes now={now} />
          <p>
            <span className="quiet">Listeners will read: </span>
            {shared && scriptApproval && reviewed
              ? `Reviewed by ${scriptApproval.by} on ${today}`
              : shared
                ? "The name of the reviewer, and the date"
                : PRIVATE}
          </p>
        </section>
      )}
      {!scriptApproval && !now.published && !shared && (
        <div className="alert stack">
          <p>The script is not approved yet.</p>
          <div className="row">
            <Link className="button" href={`/studio/${id}/script`}>
              Open the script
            </Link>
          </div>
        </div>
      )}
      <section className="card stack">
        <fieldset className="choices">
          <legend>Who can hear it</legend>
          <label className="choice">
            <input
              type="radio"
              name="audience"
              checked={!shared}
              disabled={out}
              onChange={() => setShared(false)}
            />
            <span>
              <b>Only me</b>
              <span className="quiet">Your own approval is enough.</span>
            </span>
          </label>
          <label className="choice">
            <input
              type="radio"
              name="audience"
              checked={shared}
              onChange={() => setShared(true)}
            />
            <span>
              <b>People I choose</b>
              <span className="quiet">
                Another person has to approve the script.
              </span>
            </span>
          </label>
        </fieldset>
        {shared && sharing}
        {!shared && now.people.length > 0 && (
          <div className="stack tight">
            <p>
              {now.people.map((one) => one.name).join(", ")} can still open it.
              {!now.published && " Publishing it for yourself ends that."}
            </p>
            <div className="row">
              <button
                type="button"
                className="button"
                disabled={busy}
                onClick={() => void act(removeAll)}
              >
                Remove their access
              </button>
            </div>
          </div>
        )}
      </section>
      {!asking && <Alert>{problem}</Alert>}
      <div className="actions">
        <Link
          className="button"
          href={now.published ? "/studio" : `/studio/${id}/script`}
        >
          Back
        </Link>
        {!now.published && !shared && (
          <button
            type="button"
            className="primary"
            disabled={busy || !scriptApproval}
            onClick={() => publish("me")}
          >
            Publish
          </button>
        )}
        {shared && !out && (
          <button
            type="button"
            className="primary"
            disabled={busy || changed || !reviewed}
            onClick={() => publish("shared")}
          >
            {now.published ? "Share it" : "Publish"}
          </button>
        )}
      </div>
      {asking === "withdraw" && (
        <Dialog title="Withdraw this podcast?" onClose={() => setAsking(null)}>
          <p>
            It leaves every list, and nobody can play it. You can publish it
            again later from Studio.
          </p>
          <Alert>{problem}</Alert>
          <div className="row">
            <button
              type="button"
              className="button danger"
              disabled={busy}
              onClick={() =>
                void act(async () => {
                  await studio.withdraw(now.episode_id);
                  router.push("/studio");
                })
              }
            >
              Withdraw
            </button>
            <button
              type="button"
              className="button"
              onClick={() => setAsking(null)}
            >
              Keep
            </button>
          </div>
        </Dialog>
      )}
      {asking === "version" && (
        <Dialog title="Make a new version" onClose={() => setAsking(null)}>
          <p>
            This version stays as it is, and people can hear it until the new
            one is published.
          </p>
          {(
            [
              [
                "correct",
                "Correct some lines",
                "The same documents and script. Only lines you change need approval again.",
              ],
              [
                "documents",
                "Use the newest documents",
                "The same choices. It is planned and written again.",
              ],
            ] as const
          ).map(([why, label, about]) => (
            <button
              key={why}
              type="button"
              className="hit"
              disabled={busy}
              onClick={() => {
                setAsking(null);
                void act(async () => {
                  const made = await studio.newVersion(now.episode_id, why);
                  router.push(
                    `/studio/${made}${why === "correct" ? "/script" : ""}`,
                  );
                });
              }}
            >
              <b>{label}</b>
              <span className="quiet">{about}</span>
            </button>
          ))}
          <div className="row">
            <button
              type="button"
              className="button"
              onClick={() => setAsking(null)}
            >
              Cancel
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
