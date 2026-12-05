"use client";

import { useEffect } from "react";

/** Loads the landing scripts when the browser is idle, so three.js stays out of the first load. They work on
 *  the static markup and run once: every link off the landing page is a full page load. */
export default function LandingLive() {
  useEffect(() => {
    const run = async () => {
      await import("@/landing/sections.js");
      await import("@/landing/landing.js");
      await import("@/landing/who.js");
    };
    if (window.requestIdleCallback) window.requestIdleCallback(() => void run());
    else setTimeout(() => void run(), 1);
  }, []);
  return null;
}
