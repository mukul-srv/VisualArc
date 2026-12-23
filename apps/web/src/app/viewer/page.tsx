import type { Metadata } from "next";
import { Suspense } from "react";
import { BuildMark } from "@/components/PlanLoader";
import { isGenerationId } from "@/lib/api";
import { ViewerClient } from "./ViewerClient";

// The viewer is client-only behind RequireAuth, so instant-navigation validation has nothing to render (same precedent as the /app marker pages).
export const instant = false;

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

/** A share link pasted into a chat shows the home. The picture comes from the API with the link's own token, so it stops when the link is revoked. */
export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const { project, share } = await searchParams;
  const robots = { index: false };
  if (typeof project !== "string" || !isGenerationId(project) || typeof share !== "string" || !/^[\w-]{1,100}$/.test(share)) return { robots };
  const title = "See this home in 3D";
  const images = [{ url: `/api/v1/projects/${project}/export/png?share=${share}`, width: 1200, height: 630, alt: "The home as a 3D model, seen from above" }];
  return { title, robots, openGraph: { title, images }, twitter: { card: "summary_large_image", title, images } };
}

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
