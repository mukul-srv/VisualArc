"use client";

import { useSearchParams } from "next/navigation";
import { ModelViewer } from "@/components/ModelViewer";

export function ViewerClient() {
  // The layout wraps this in RequireAuth allowShare. A new query (another model opened in this page) remounts the viewer.
  const q = useSearchParams();
  const g = (k: string) => q.get(k);
  return (
    <>
      <ModelViewer key={q.toString()} params={{ project: g("project"), floor: g("floor"), version: g("version"), generation: g("generation"), model: g("model"), share: g("share") }} />
    </>
  );
}
