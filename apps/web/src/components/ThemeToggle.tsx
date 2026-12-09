"use client";

import { useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { applyTheme, nextTheme, storedTheme, type ThemePref } from "../lib/theme";
import type { IconName } from "./Sprite";
import Icon from "./Icon";

const ICON: Record<ThemePref, IconName> = { light: "sun", dark: "moon" };

/** A quiet icon button that flips light and dark. The label names the current look, the tooltip the other. */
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
    <button type="button" className={className} aria-label={`Theme: ${pref}`} title={`Theme: ${pref}. Click for ${nextTheme(pref)}`} onClick={(e) => {
      const b = e.currentTarget.getBoundingClientRect();
      applyTheme(nextTheme(pref), { x: b.x + b.width / 2, y: b.y + b.height / 2 });
    }}>
      <Icon name={ICON[pref]} />
    </button>
  );
}
