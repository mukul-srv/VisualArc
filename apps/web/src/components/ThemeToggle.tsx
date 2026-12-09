"use client";

import { useEffect, useState } from "react";
import { applyTheme, nextTheme, storedTheme, watchSystemTheme, type ThemePref } from "../lib/theme";
import type { IconName } from "./Sprite";
import Icon from "./Icon";

const ICON: Record<ThemePref, IconName> = { system: "contrast", light: "sun", dark: "moon" };

/** A quiet icon button that cycles system, light, dark. The label names the current choice, the tooltip the next. */
export function ThemeToggle({ className }: { className?: string }) {
  const [pref, setPref] = useState<ThemePref>("system");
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

/** The standalone pages have no shell to follow the OS theme while the choice is "system". */
export const useSystemTheme = () => useEffect(watchSystemTheme, []);
