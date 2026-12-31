import type { ReactNode } from "react";

export type TagTone = "neutral" | "green" | "blue" | "amber" | "red";

export function Tag({
  tone = "neutral",
  children,
}: {
  tone?: TagTone;
  children: ReactNode;
}) {
  return (
    <span className={tone === "neutral" ? "tag" : `tag ${tone}`}>
      {children}
    </span>
  );
}
