"use client";

import { ModelViewer } from "@/components/ModelViewer";
import { ThemeToggle, useSystemTheme } from "@/components/ThemeToggle";

export function ViewerClient() {
  useSystemTheme();
  // The query is read once on the client; the layout wraps this in RequireAuth allowShare.
  const q = new URLSearchParams(typeof window === "undefined" ? "" : window.location.search);
  const g = (k: string) => q.get(k);
  return (
    <>
      <ModelViewer params={{ project: g("project"), floor: g("floor"), version: g("version"), generation: g("generation"), model: g("model"), share: g("share") }} />
      <ThemeToggle className="viewer-theme glass" />
    </>
  );
}
