import type { Metadata } from "next";
import type { ReactNode } from "react";

// Signed-in workspace: keep crawlers out. Metadata inherits to every /app/* page.
export const metadata: Metadata = { robots: { index: false, follow: false } };

export default function WorkspaceGroupLayout({ children }: { children: ReactNode }) {
  return children;
}
