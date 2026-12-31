"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";

import { api, ApiError } from "@/lib/api";
import { Frame } from "./frame";
import { SignIn } from "./sign-in";

/** Shows its content to a signed-in person, and the sign-in form to anyone else. */
export function SignedIn({ children }: { children: ReactNode }) {
  const [state, setState] = useState<"checking" | "in" | "out" | "down">(
    "checking",
  );
  const check = useCallback(
    () =>
      api.me().then(
        () => setState("in"),
        (error: unknown) =>
          setState(
            error instanceof ApiError && error.status === 401 ? "out" : "down",
          ),
      ),
    [],
  );
  useEffect(() => void check(), [check]);

  const signOut = () => {
    api.signOut().then(
      () => setState("out"),
      () => setState("down"),
    );
  };

  return (
    <Frame onSignOut={state === "in" ? signOut : undefined}>
      {state === "checking" && <p role="status">Loading</p>}
      {state === "out" && <SignIn onDone={() => void check()} />}
      {state === "down" && (
        <div role="alert" className="alert">
          <p>We could not reach Citecast.</p>
          <button type="button" className="button" onClick={() => void check()}>
            Try again
          </button>
        </div>
      )}
      {state === "in" && children}
    </Frame>
  );
}
