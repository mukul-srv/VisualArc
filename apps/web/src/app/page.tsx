import type { Metadata } from "next";
import { readFileSync } from "node:fs";
import path from "node:path";
import LandingLive from "@/components/landing/LandingLive";
import "@/landing/base.css";
import "@/landing/landing-page.css";
import "@/landing/controls.css";

export const metadata: Metadata = { title: { absolute: "Edifeye: floor plans to 3D models" } };

// Set on the static demo host, which has no API: no accounts there.
const DEMO_ONLY = process.env.NEXT_PUBLIC_DEMO_ONLY === "1";
const ACCOUNT = '<p><a href="/app">Open workspace</a> · <a href="/login">Log in</a> · <a href="/register">Create account</a></p>';

// The complete page is static markup (src/landing/body.html, our own file), readable without script;
// LandingLive adds the 3D and scroll scenes on top. Claims there must match README.md.
export default function LandingPage() {
  const html = readFileSync(path.join(process.cwd(), "src/landing/body.html"), "utf8");
  return (
    <>
      <div data-landing style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: DEMO_ONLY ? html : html.replace(/(<nav class="b" aria-label="Sheet index">[\s\S]*?)<\/nav>/, `$1${ACCOUNT}</nav>`) }} />
      <LandingLive />
    </>
  );
}
