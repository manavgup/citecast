"use client";

import type { Passage } from "@/lib/types";

export function SourcePanel({
  passage,
  chosen,
  onClose,
}: {
  passage: Passage;
  /** The listener picked it. Otherwise it follows the voice, and a phone does not show it. */
  chosen: boolean;
  onClose: () => void;
}) {
  const page = passage.page ? `, slide ${passage.page}` : "";
  return (
    <aside
      className={chosen ? "card source" : "card source auto"}
      aria-label="Source"
    >
      <div className="between">
        <h2>{chosen ? "Source you chose" : "Source for this line"}</h2>
        {chosen && (
          <button type="button" className="plain" onClick={onClose}>
            Close
          </button>
        )}
      </div>
      <p className="quiet">
        {passage.source}
        {page}
      </p>
      <p style={{ fontWeight: 600 }}>{passage.heading}</p>
      <blockquote>{passage.text}</blockquote>
      {passage.url && (
        <a
          className="button"
          href={`${passage.url}#page=${passage.page ?? 1}`}
          target="_blank"
          rel="noreferrer"
        >
          Open the slide
        </a>
      )}
    </aside>
  );
}
