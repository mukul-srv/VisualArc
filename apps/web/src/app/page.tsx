import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: { absolute: "Visual Arc: floor plans to 3D models" } };

// Set on the static demo host, which has no API: no accounts there.
const DEMO_ONLY = process.env.NEXT_PUBLIC_DEMO_ONLY === "1";

// Skeleton only; visual design is a later pass. Claims here must match README.md.
export default function LandingPage() {
  return (
    <main>
      <h1>Visual Arc</h1>
      <p>Turns a restricted, documented kind of 2D floor plan into a measurable 3D building model you can inspect in the browser.</p>
      <p>
        <a href="/viewer?model=demo_openings">Open the 3D demo</a> (sample building, no account needed)
      </p>
      {!DEMO_ONLY && (
        <nav aria-label="Account">
          <Link href="/app">Open workspace</Link> · <Link href="/login">Log in</Link> · <Link href="/register">Create account</Link>
        </nav>
      )}

      <h2>How it works</h2>
      <ol>
        <li>Read a DXF floor plan and list what is in it.</li>
        <li>Build a building model where each value records its provenance: from the drawing, from you, a default or inferred.</li>
        <li>Report unsupported or ambiguous input instead of guessing.</li>
        <li>Export 3D geometry and view it in the browser.</li>
      </ol>

      <h2>Supported drawings and limits</h2>
      <ul>
        <li>Walls are pairs of straight face lines on agreed layers. Doors and windows are marked rectangles in wall gaps.</li>
        <li>Wall height is not in a plan: you supply it.</li>
        <li>Drawings outside the supported convention are reported, and may be blocked.</li>
      </ul>
      {DEMO_ONLY && <p>This online demo shows one sample building. Uploading your own drawings needs a local install.</p>}
    </main>
  );
}
