import type { Metadata } from "next";
import { readFileSync } from "node:fs";
import path from "node:path";
import PlanLoader from "@/components/PlanLoader";
import DemoLive from "@/components/demo/DemoLive";
import "@/landing/base.css";
import "@/demo/workspace.css";
import "@/landing/controls.css";

export const metadata: Metadata = { title: "villa-gf · Free demo" };

// The furnished demo workspace: static markup (src/demo/body.html, our own file), no account and no API.
// Every link off it is a plain <a>, so its unscoped stylesheets never follow into the app.
const HTML = readFileSync(path.join(process.cwd(), "src/demo/body.html"), "utf8");
export default function DemoPage() {
  const html = HTML;
  return (
    <>
      <div className="boot first"><PlanLoader label="Setting out" /></div>
      <div data-landing style={{ display: "contents" }} dangerouslySetInnerHTML={{ __html: html }} />
      <DemoLive />
    </>
  );
}
