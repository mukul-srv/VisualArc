import { Suspense } from "react";
import { BuildMark } from "@/components/PlanLoader";
import { ViewerClient } from "./ViewerClient";

// The viewer is client-only behind RequireAuth, so instant-navigation validation has nothing to render (same precedent as the /app marker pages).
export const instant = false;

export default function ViewerPage() {
  // useSearchParams needs a boundary in a static page; the fallback is the viewer's own loading look
  return (
    <Suspense
      fallback={
        <div className="viewer-root" style={{ position: "fixed", inset: 0 }}>
          <div className="viewer-loading" aria-hidden="true">
            <BuildMark />
          </div>
        </div>
      }
    >
      <ViewerClient />
    </Suspense>
  );
}
