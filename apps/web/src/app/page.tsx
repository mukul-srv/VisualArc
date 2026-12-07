import type { Metadata } from "next";
import { readFileSync } from "node:fs";
import path from "node:path";
import PlanLoader from "@/components/PlanLoader";
import LandingAuth from "@/components/landing/LandingAuth";
import LandingLive from "@/components/landing/LandingLive";
import { landingHtml } from "@/lib/landing-html";
import "@/landing/base.css";
import "@/landing/landing-page.css";
import "@/landing/controls.css";

export const metadata: Metadata = { title: { absolute: "Edifeye: floor plans to 3D models" } };

// Set on the static demo host, which has no API: no accounts there.
const DEMO_ONLY = process.env.NEXT_PUBLIC_DEMO_ONLY === "1";

// The complete page is static markup (src/landing/body.html, our own file), readable without script;
// LandingLive adds the 3D and scroll scenes on top. Claims there must match README.md.
export default function LandingPage() {
  const html = readFileSync(path.join(process.cwd(), "src/landing/body.html"), "utf8");
  return (
    <>
      <div className="boot first"><PlanLoader label="Setting out" /></div>
      <div data-landing style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: landingHtml(html, DEMO_ONLY) }} />
      <LandingLive />
      {!DEMO_ONLY && <LandingAuth />}
    </>
  );
}
