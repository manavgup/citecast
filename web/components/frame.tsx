"use client";

import Link from "next/link";
import type { ReactNode } from "react";

export function Frame({
  children,
  onSignOut,
}: {
  children: ReactNode;
  /** Missing when nobody is signed in. */
  onSignOut?: () => void;
}) {
  return (
    <>
      <header className="top">
        <strong>Citecast</strong>
        {onSignOut && (
          <nav aria-label="Main">
            <Link className="plain" href="/">
              Episodes
            </Link>
            <Link className="plain" href="/studio">
              Studio
            </Link>
            <button type="button" className="plain" onClick={onSignOut}>
              Sign out
            </button>
          </nav>
        )}
      </header>
      <main>{children}</main>
    </>
  );
}
