"use client";

import type { ReactNode } from "react";

import { Button, ButtonLink } from "./ui";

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
            <ButtonLink variant="plain" href="/">
              Episodes
            </ButtonLink>
            <ButtonLink variant="plain" href="/studio">
              Studio
            </ButtonLink>
            <Button variant="plain" onClick={onSignOut}>
              Sign out
            </Button>
          </nav>
        )}
      </header>
      <main>{children}</main>
    </>
  );
}
