"use client";

import { useState, type SyntheticEvent } from "react";

import { api, ApiError } from "@/lib/api";

import { Alert, Button, Card, Field } from "./ui";

const REASONS: Record<string, string> = {
  wrong_name_or_password: "That name or password is not right.",
  try_again: "Many people are signing in. Try again in a moment.",
  offline: "We could not reach Citecast. Check your connection and try again.",
};

export function SignIn({ onDone }: { onDone: () => void }) {
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setProblem("");
    try {
      await api.signIn(String(form.get("name")), String(form.get("password")));
      onDone();
    } catch (error) {
      const code = error instanceof ApiError ? error.code : "";
      setProblem(REASONS[code] ?? "Sign-in did not work. Try again.");
      setBusy(false);
    }
  };

  return (
    <div className="sign-in">
      <div>
        <h1>Sign in to Citecast</h1>
        <p style={{ marginTop: 8 }}>
          Podcasts that say only what your documents support. Ask a question at
          any time.
        </p>
      </div>
      {problem && <Alert>{problem}</Alert>}
      <Card>
        <form onSubmit={submit}>
          <Field
            label="Name"
            name="name"
            autoComplete="username"
            autoFocus
            required
          />
          <Field
            label="Password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
          />
          <Button type="submit" variant="primary" disabled={busy}>
            {busy ? "Signing in" : "Sign in"}
          </Button>
          <p className="quiet">Only invited people can sign in.</p>
        </form>
      </Card>
    </div>
  );
}
