"use client";

import { useEffect } from "react";

/** Loads the demo script when the browser is idle; it works on the static markup and runs once. */
export default function DemoLive() {
  useEffect(() => {
    const run = () => void import("@/demo/workspace.js");
    if (window.requestIdleCallback) window.requestIdleCallback(run);
    else setTimeout(run, 1);
  }, []);
  return null;
}
