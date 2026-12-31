"use client";

import Link from "next/link";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";

import { api, ApiError } from "@/lib/api";
import { Session } from "@/lib/session";
import { TwoElements } from "@/lib/sound";
import { clock } from "@/lib/timeline";
import { AskBox } from "./ask-box";
import { Chapters, MyQuestions } from "./lists";
import { NewVersionOffer } from "./new-version";
import { SourcePanel } from "./source-panel";
import { Transcript } from "./transcript";
import { Transport } from "./transport";

/** Each browser keeps its own place in an episode (ES-01 section 7). */
function deviceId(): string {
  const made = crypto.randomUUID();
  try {
    const known = localStorage.getItem("citecast-device");
    if (known) return known;
    localStorage.setItem("citecast-device", made);
  } catch {
    // Storage is switched off. This visit is then a device of its own.
  }
  return made;
}

export function Listen({ version }: { version: string }) {
  const [session, setSession] = useState<Session | null>(null);
  const [problem, setProblem] = useState<"" | "missing" | "failed">("");

  useEffect(() => {
    let current: Session | null = null;
    let gone = false;
    const start = async () => {
      const branch = await api.open(version);
      const device = deviceId();
      const [playlist, place] = await Promise.all([
        api.playlist(branch),
        api.progress(branch, device).catch(() => null),
      ]);
      if (gone) return;
      current = new Session(api, new TwoElements(), playlist, device, place);
      // A newer version offered on an earlier visit is not offered again.
      const seen = rememberedOffer(playlist.branch_id);
      if (seen && seen === playlist.newer_version_id) current.keepCopy();
      setSession(current);
    };
    start().catch((error: unknown) => {
      const missing = error instanceof ApiError && error.status === 404;
      if (!gone) setProblem(missing ? "missing" : "failed");
    });
    const hide = () => {
      if (document.hidden) current?.save();
    };
    const leave = () => current?.save();
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", leave);
    return () => {
      gone = true;
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", leave);
      current?.close();
    };
  }, [version]);

  if (problem)
    return (
      <div role="alert" className="alert">
        <p style={{ marginBottom: 12 }}>
          {problem === "missing"
            ? "This episode does not exist, or you do not have access to it."
            : "This episode could not open. Your place is saved."}
        </p>
        <Link className="button" href="/">
          Back to episodes
        </Link>
      </div>
    );
  if (!session) return <p role="status">Opening the episode</p>;
  return <Player session={session} />;
}

const TABS = ["Transcript", "Chapters", "My questions"] as const;

function Player({ session }: { session: Session }) {
  const now = useSyncExternalStore(
    session.subscribe,
    session.read,
    session.read,
  );
  const { playlist, timeline, heard } = now;
  const [tab, setTab] = useState<(typeof TABS)[number]>("Transcript");
  const [following, setFollowing] = useState(true);
  const [cited, setCited] = useState<string | null>(null);
  const tabs = useRef<HTMLDivElement>(null);
  const line = timeline.lines[heard.index];
  const chapter = timeline.chapters.find((c) => c.number === line?.chapter);

  useKeys(session);
  useLockScreen(session, playlist.title, now.playing);
  useLookForNewer(session);

  // The source of the line being spoken, or of the last line that had one.
  const latest = useMemo(() => {
    for (let n = heard.index; n >= 0; n--) {
      const cites = timeline.lines[n]?.citations;
      if (cites?.[0]) return cites[0];
    }
    return null;
  }, [timeline, heard.index]);
  const passage = playlist.passages[cited ?? latest ?? ""];

  return (
    <>
      <div className="player-head">
        <div>
          <p className="quiet">
            Sample episode
            {chapter &&
              ` · Chapter ${chapter.number} of ${timeline.chapters.length}`}
            {timeline.added >= 0.5 && ` · ${clock(timeline.added)} added`}
          </p>
          <h1>{playlist.title}</h1>
        </div>
        <div className="row">
          <span className="tag">AI-generated</span>
          {timeline.added > 0 && <span className="tag blue">Your copy</span>}
        </div>
      </div>
      {now.newerOffer && (
        <div className="newer">
          <NewVersionOffer
            version={now.newerOffer}
            onKeep={() => {
              rememberOffer(playlist.branch_id, now.newerOffer ?? "");
              session.keepCopy();
            }}
            onOpen={() =>
              rememberOffer(playlist.branch_id, now.newerOffer ?? "")
            }
          />
        </div>
      )}
      <div className="deck">
        <Transport session={session} now={now} />
        <div
          className="tabs"
          role="tablist"
          aria-label="Episode"
          ref={tabs}
          onKeyDown={(event) => {
            const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
            if (!step) return;
            event.stopPropagation();
            const to = (TABS.indexOf(tab) + step + TABS.length) % TABS.length;
            setTab(TABS[to] ?? "Transcript");
            tabs.current?.querySelectorAll("button")[to]?.focus();
          }}
        >
          {TABS.map((name) => (
            <button
              key={name}
              type="button"
              role="tab"
              id={`tab-${name}`}
              aria-selected={tab === name}
              aria-controls="panel"
              tabIndex={tab === name ? 0 : -1}
              onClick={() => setTab(name)}
            >
              {name}
            </button>
          ))}
          {tab === "Transcript" && !following && (
            <button
              type="button"
              className="button"
              onClick={() => setFollowing(true)}
            >
              Back to current word
            </button>
          )}
        </div>
      </div>
      <div className="columns">
        <section
          className="card"
          id="panel"
          role="tabpanel"
          aria-labelledby={`tab-${tab}`}
        >
          {tab === "Transcript" && (
            <Transcript
              session={session}
              now={now}
              following={following}
              onScrollAway={() => setFollowing(false)}
              onCite={setCited}
            />
          )}
          {tab === "Chapters" && (
            <Chapters
              now={now}
              onPlay={(at) => {
                session.seek(at);
                session.play();
              }}
            />
          )}
          {tab === "My questions" && (
            <MyQuestions session={session} now={now} />
          )}
        </section>
        {passage && (
          <SourcePanel
            passage={passage}
            chosen={cited !== null}
            onClose={() => setCited(null)}
          />
        )}
      </div>
      <AskBox session={session} now={now} />
      <p className="quiet" style={{ margin: "4px 0 20px" }}>
        {playlist.about}
      </p>
    </>
  );
}

const OFFER_KEY = "citecast-offer";
const LOOK_MS = 15_000;

function rememberedOffer(branch: string): string | null {
  try {
    return localStorage.getItem(`${OFFER_KEY}:${branch}`);
  } catch {
    return null;
  }
}

function rememberOffer(branch: string, version: string) {
  try {
    localStorage.setItem(`${OFFER_KEY}:${branch}`, version);
  } catch {
    // Storage is switched off. The offer still appears only once in this visit.
  }
}

/** Publishing a new version does not change this copy, so the player looks for it. */
function useLookForNewer(session: Session) {
  useEffect(() => {
    const look = () => {
      if (!document.hidden) void session.look();
    };
    const timer = window.setInterval(look, LOOK_MS);
    document.addEventListener("visibilitychange", look);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [session]);
}

function useKeys(session: Session) {
  useEffect(() => {
    const speeds = [0.75, 1, 1.25, 1.5, 2];
    const press = (event: KeyboardEvent) => {
      const on = event.target as HTMLElement;
      // No shortcut acts while typing, or on a control that uses the key itself.
      const busy = on.closest("input, textarea, button, a, [data-keys]");
      if (busy || event.ctrlKey || event.metaKey || event.altKey) return;
      const at = speeds.indexOf(session.snapshot.rate);
      const actions: Record<string, () => void> = {
        " ": () => session.toggle(),
        ArrowLeft: () => session.skip(-15),
        ArrowRight: () => session.skip(15),
        ArrowUp: () => session.setRate(speeds[Math.min(4, at + 1)] ?? 1),
        ArrowDown: () => session.setRate(speeds[Math.max(0, at - 1)] ?? 1),
      };
      const act = actions[event.key];
      if (!act) return;
      event.preventDefault();
      act();
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [session]);
}

/** Play controls on a locked phone and on headsets. */
function useLockScreen(session: Session, title: string, playing: boolean) {
  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    const media = navigator.mediaSession;
    media.metadata = new MediaMetadata({ title, artist: "Citecast" });
    const actions: [MediaSessionAction, () => void][] = [
      ["play", () => session.play()],
      ["pause", () => session.pause()],
      ["seekbackward", () => session.skip(-15)],
      ["seekforward", () => session.skip(15)],
    ];
    actions.forEach(([name, act]) => media.setActionHandler(name, act));
    return () =>
      actions.forEach(([name]) => media.setActionHandler(name, null));
  }, [session, title]);
  useEffect(() => {
    if ("mediaSession" in navigator)
      navigator.mediaSession.playbackState = playing ? "playing" : "paused";
  }, [playing]);
}
