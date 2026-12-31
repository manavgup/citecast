import type { Metadata } from "next";
import type { ReactNode } from "react";

import { SignedIn } from "@/components/signed-in";
import "./studio.css";

export const metadata: Metadata = { title: "Studio · Citecast" };

export default function Layout({ children }: { children: ReactNode }) {
  return <SignedIn>{children}</SignedIn>;
}
