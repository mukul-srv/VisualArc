import { Suspense } from "react";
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
            <svg viewBox="0 0 32 32" width="72" height="72">
              <use href="#edifeye-mark" />
            </svg>
          </div>
        </div>
      }
    >
      <ViewerClient />
    </Suspense>
  );
}
