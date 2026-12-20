"use client";

import { useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { applyTheme, nextTheme, storedTheme, type ThemePref } from "../lib/theme";
import Icon from "./Icon";

/** A quiet icon button that flips light and dark. The icon follows html[data-theme] in CSS, so it never flashes the wrong one. */
export function ThemeToggle({ className }: { className?: string }) {
  const [pref, setPref] = useState<ThemePref>("light");
  useEffect(() => {
    const read = () => setPref(storedTheme());
    const flush = () => flushSync(read);
    read();
    document.addEventListener("theme", flush); // View > Change theme moves it too (flushed: the transition snapshots right after)
    return () => document.removeEventListener("theme", flush);
  }, []);
  return (
    <button type="button" className={className} aria-label="Dark theme" aria-pressed={pref === "dark"} title={`Switch to ${nextTheme(pref)}`} onClick={(e) => {
      const b = e.currentTarget.getBoundingClientRect();
      applyTheme(nextTheme(pref), { x: b.x + b.width / 2, y: b.y + b.height / 2 });
    }}>
      <span className="theme-sun"><Icon name="sun" /></span><span className="theme-moon"><Icon name="moon" /></span>
    </button>
  );
}
