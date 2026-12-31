"use client";

import type { Passage } from "@/lib/types";
import { Marked } from "./studio/parts";

export function SourcePanel({
  passage,
  chosen,
  onOpen,
  onClose,
}: {
  passage: Passage;
  /** The listener picked it. Otherwise it follows the voice, and a phone does not show it. */
  chosen: boolean;
  /** Opens the whole page. A hand-written sample has only the passage. */
  onOpen: () => void;
  onClose: () => void;
}) {
  const unit = passage.mark ? "page" : "slide";
  const page = passage.page ? `, ${unit} ${passage.page}` : "";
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
      <blockquote>
        <Marked text={passage.text} mark={passage.mark} />
      </blockquote>
      {passage.mark && (
        <button type="button" className="button" onClick={onOpen}>
          Show the whole page
        </button>
      )}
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
