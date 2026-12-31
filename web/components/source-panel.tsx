"use client";

import type { Passage } from "@/lib/types";
import { Marked } from "./studio/parts";

import { Button, ButtonLink } from "./ui";

export function SourcePanel({
  passage,
  chosen,
  asked = chosen,
  onOpen,
  onClose,
}: {
  passage: Passage;
  /** The listener picked it. Otherwise it follows the voice. */
  chosen: boolean;
  /** A phone shows it only if the listener asked for it. */
  asked?: boolean;
  /** Opens the whole page. A hand-written sample has only the passage. */
  onOpen: () => void;
  onClose: () => void;
}) {
  const unit = passage.mark ? "page" : "slide";
  const page = passage.page ? `, ${unit} ${passage.page}` : "";
  return (
    <aside
      id="source-panel"
      className={asked ? "card source" : "card source auto"}
      aria-label="Source"
    >
      <div className="between">
        <h2>{chosen ? "Source you chose" : "Source for this line"}</h2>
        <Button variant="plain" onClick={onClose}>
          Close
        </Button>
      </div>
      <p className="quiet">
        {passage.source}
        {page}
      </p>
      <p className="source-heading">{passage.heading}</p>
      <blockquote>
        <Marked text={passage.text} mark={passage.mark} />
      </blockquote>
      {passage.mark && <Button onClick={onOpen}>Show the whole page</Button>}
      {passage.url && (
        <ButtonLink
          href={`${passage.url}#page=${passage.page ?? 1}`}
          target="_blank"
          rel="noreferrer"
        >
          Open the slide
        </ButtonLink>
      )}
    </aside>
  );
}
