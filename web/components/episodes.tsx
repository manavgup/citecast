"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { Episode } from "@/lib/types";

const minutes = (ms: number | null) =>
  ms === null ? "" : ` · ${Math.max(1, Math.round(ms / 60_000))} min`;

function progress(percent: number | null) {
  if (percent === null) return "Not started";
  return percent >= 99 ? "Finished" : `In progress, ${percent}%`;
}

const verb = (episode: Episode) =>
  episode.percent === null ? "Play" : "Resume";

export function Episodes() {
  const [episodes, setEpisodes] = useState<Episode[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    api.episodes().then(setEpisodes, () => setFailed(true));
  }, []);

  return (
    <>
      <p className="quiet">
        Two samples written by hand, and the podcasts you can hear
      </p>
      <h1>Your episodes</h1>
      <div className="episodes" aria-busy={!episodes && !failed}>
        {failed && (
          <div role="alert" className="alert">
            Your episodes could not load. Reload the page to try again.
          </div>
        )}
        {episodes?.length === 0 && (
          <section className="card">
            <h2>Nothing to play yet</h2>
            <p>An episode appears here when its audio is ready.</p>
          </section>
        )}
        {episodes?.map((episode) => (
          <section className="card episode" key={episode.id}>
            <div>
              <h2>{episode.title}</h2>
              <p className="quiet">
                {episode.chapters} chapters
                {minutes(episode.duration_ms)}
              </p>
              {episode.label && <p className="quiet">{episode.label}</p>}
            </div>
            <div className="row">
              <span className="tag">AI-generated</span>
              <Link
                className="primary"
                href={`/listen/${episode.id}`}
                aria-label={`${verb(episode)} ${episode.title}`}
              >
                {verb(episode)}
              </Link>
            </div>
            <div className="done">
              <div className="meter">
                <i style={{ width: `${episode.percent ?? 0}%` }} />
              </div>
              <p className="quiet">{progress(episode.percent)}</p>
            </div>
          </section>
        ))}
      </div>
    </>
  );
}
