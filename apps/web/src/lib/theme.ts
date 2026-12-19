// Light / dark theme. The choice is stored under THEME_KEY; <html data-theme> holds the look.
// First visit (nothing stored) follows the OS once; a stored legacy "system" is replaced by the look it resolved to.
// themeInitScript runs in <head> before first paint, so a reload never flashes the wrong theme.
import { transitionTheme, type Point } from "./theme-transition";

export type ThemePref = "light" | "dark";
export const THEME_KEY = "edifeye-theme";

export const parseTheme = (v: unknown): ThemePref | null => (v === "light" || v === "dark" ? v : null);
export const resolveTheme = (stored: unknown, systemDark: boolean): ThemePref => parseTheme(stored) ?? (systemDark ? "dark" : "light");
export const nextTheme = (pref: ThemePref): ThemePref => (pref === "dark" ? "light" : "dark");

export const THEME_COLORS = { light: "#F2F1EE", dark: "#17181A" } as const; // = --page in tokens.css

export const themeInitScript = `(function(){try{var k=${JSON.stringify(THEME_KEY)},p=localStorage.getItem(k);var l=p==="dark"||p==="light"?p:matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";if(p==="system")localStorage.setItem(k,l);document.documentElement.dataset.theme=l;var c=${JSON.stringify(THEME_COLORS)}[l],m=function(){document.querySelectorAll('meta[name="theme-color"]').forEach(function(e){e.setAttribute("content",c)})};m();document.addEventListener("DOMContentLoaded",m)}catch(e){}})()`;

/** Browser chrome follows the in-app choice, not just the OS: both theme-color metas get the resolved colour. */
const paintChrome = (look: ThemePref) => document.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.setAttribute("content", THEME_COLORS[look]));

const dark = () => matchMedia("(prefers-color-scheme: dark)").matches;

/** The saved choice; with none (or the old "system"), the OS look, saved so the next read agrees. */
export function storedTheme(): ThemePref {
  try {
    const raw = localStorage.getItem(THEME_KEY);
    const look = resolveTheme(raw, dark());
    if (raw === "system") localStorage.setItem(THEME_KEY, look);
    return look;
  } catch {
    return resolveTheme(null, dark());
  }
}

/** Save the choice, set the look (eased, from `at`: see theme-transition.ts) and tell canvases (they cannot read CSS variables) to re-read the tokens. */
export function applyTheme(pref: ThemePref, at?: Point): void {
  try {
    localStorage.setItem(THEME_KEY, pref);
  } catch {}
  transitionTheme(() => {
    document.documentElement.dataset.theme = pref;
    paintChrome(pref);
    document.dispatchEvent(new Event("theme"));
  }, at);
}
