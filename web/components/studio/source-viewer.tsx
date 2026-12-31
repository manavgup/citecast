"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError } from "@/lib/api";
import { inWords, studio, type SourcePage } from "@/lib/studio";
import { Marked } from "./parts";

type Opened = { quote: string } | { document: string };

/** The text that was read from a page, with the quote marked (ES-04 section 10). */
export function SourceViewer({
  open,
  onClose,
}: {
  open: Opened;
  onClose: () => void;
}) {
  const [page, setPage] = useState<SourcePage | null>(null);
  const [problem, setProblem] = useState("");
  // The page of the quote keeps its mark when the reader comes back to it.
  const [quoted, setQuoted] = useState<SourcePage | null>(null);
  const text = useRef<HTMLDivElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const key = "quote" in open ? open.quote : open.document;
  const isQuote = "quote" in open;

  useEffect(() => {
    let gone = false;
    const before = document.activeElement as HTMLElement | null;
    title.current?.focus({ preventScroll: true });
    (isQuote ? studio.quote(key) : studio.text(key, 1)).then(
      (found) => {
        if (gone) return;
        setPage(found);
        if (isQuote) setQuoted(found);
      },
      (error: unknown) => {
        if (gone) return;
        const removed = error instanceof ApiError && error.status === 404;
        setProblem(removed ? "This source has been removed." : inWords(error));
      },
    );
    return () => {
      gone = true;
      before?.focus({ preventScroll: true });
    };
  }, [key, isQuote]);

  useEffect(() => {
    const box = text.current;
    if (!box) return;
    const mark = box.querySelector("mark");
    // Only this box moves. The page behind it stays where it is.
    box.scrollTop = mark
      ? mark.getBoundingClientRect().top -
        box.getBoundingClientRect().top +
        box.scrollTop -
        box.clientHeight / 3
      : 0;
  }, [page]);

  const turn = (part: number) => {
    if (!page) return;
    if (quoted?.part === part) return setPage(quoted);
    studio.text(page.document_version_id, part).then(
      (found) => {
        setProblem("");
        setPage(found);
      },
      (error: unknown) => setProblem(inWords(error)),
    );
  };
  const unit = page?.kind === "pptx" ? "Slide" : page?.page ? "Page" : "Part";

  return (
    <aside
      className="viewer"
      aria-label="Source page"
      data-keys
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        // Not also what is under it.
        event.stopPropagation();
        onClose();
      }}
    >
      <div className="between">
        <h2 ref={title} tabIndex={-1}>
          {page?.document ?? "Source"}
        </h2>
        <button type="button" className="plain" onClick={onClose}>
          Close
        </button>
      </div>
      {page && (
        <p className="quiet">
          Version {page.version} · {unit} {page.part} of {page.parts}
        </p>
      )}
      {problem && <p role="alert">{problem}</p>}
      {!page && !problem && <p role="status">Opening the source</p>}
      {page && (
        <>
          <div
            className="page"
            ref={text}
            tabIndex={0}
            aria-label={`${unit} ${page.part}`}
          >
            {page.passages.length === 0 && (
              <p className="quiet">There is no text on this page.</p>
            )}
            {page.passages.map((one, number) => {
              const before = page.passages[number - 1]?.heading;
              const title = one.heading !== before && one.heading;
              return (
                <div key={one.id}>
                  {title && <h3>{title}</h3>}
                  <p
                    className={
                      one.id === page.passage_id
                        ? "cited"
                        : one.left_out
                          ? "left-out"
                          : undefined
                    }
                  >
                    <Marked
                      text={one.text}
                      mark={one.id === page.passage_id ? page.mark : undefined}
                    />
                  </p>
                </div>
              );
            })}
          </div>
          <div className="row">
            <button
              type="button"
              className="button"
              disabled={page.part <= 1}
              onClick={() => turn(page.part - 1)}
            >
              Previous {unit.toLowerCase()}
            </button>
            <button
              type="button"
              className="button"
              disabled={page.part >= page.parts}
              onClick={() => turn(page.part + 1)}
            >
              Next {unit.toLowerCase()}
            </button>
            <a
              className="button"
              href={`/api${page.original}${page.kind === "pdf" ? `#page=${page.part}` : ""}`}
              target="_blank"
              rel="noreferrer"
            >
              Open the original
            </a>
          </div>
          <p className="quiet">
            This is the text that we read, not a picture of the page.
          </p>
        </>
      )}
    </aside>
  );
}
