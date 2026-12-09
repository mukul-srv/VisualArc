"use client";

import { useEffect, useState } from "react";
import { applyTheme, nextTheme, storedTheme, type ThemePref } from "../lib/theme";
import type { IconName } from "./Sprite";
import Icon from "./Icon";

const ICON: Record<ThemePref, IconName> = { light: "sun", dark: "moon" };

/** A quiet icon button that flips light and dark. The label names the current look, the tooltip the other. */
export function ThemeToggle({ className }: { className?: string }) {
  const [pref, setPref] = useState<ThemePref>("light");
  useEffect(() => {
    const read = () => setPref(storedTheme());
    read();
    document.addEventListener("theme", read); // View > Change theme moves it too
    return () => document.removeEventListener("theme", read);
  }, []);
  return (
    <button type="button" className={className} aria-label={`Theme: ${pref}`} title={`Theme: ${pref}. Click for ${nextTheme(pref)}`} onClick={() => applyTheme(nextTheme(pref))}>
      <Icon name={ICON[pref]} />
    </button>
  );
}
