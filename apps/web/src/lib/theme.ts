// Light / dark / system theme. The choice is stored under THEME_KEY; <html data-theme> holds the resolved look.
// themeInitScript runs in <head> before first paint, so a reload never flashes the wrong theme.
export type ThemePref = "light" | "dark" | "system";
export const THEME_KEY = "edifeye-theme";
const ORDER: ThemePref[] = ["system", "light", "dark"];

export const parseTheme = (v: unknown): ThemePref => (v === "light" || v === "dark" ? v : "system");
export const resolveTheme = (pref: ThemePref, systemDark: boolean): "light" | "dark" => (pref === "system" ? (systemDark ? "dark" : "light") : pref);
export const nextTheme = (pref: ThemePref): ThemePref => ORDER[(ORDER.indexOf(pref) + 1) % ORDER.length];

export const themeInitScript = `(function(){try{var p=localStorage.getItem(${JSON.stringify(THEME_KEY)});var d=p==="dark"||(p!=="light"&&matchMedia("(prefers-color-scheme: dark)").matches);document.documentElement.dataset.theme=d?"dark":"light"}catch(e){}})()`;

export const THEME_COLORS = { light: "#F2F1EE", dark: "#17181A" } as const; // = --page in tokens.css

/** Browser chrome follows the in-app choice, not just the OS: both theme-color metas get the resolved colour. */
const paintChrome = (look: "light" | "dark") => document.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.setAttribute("content", THEME_COLORS[look]));

const dark = () => matchMedia("(prefers-color-scheme: dark)").matches;

export function storedTheme(): ThemePref {
  try {
    return parseTheme(localStorage.getItem(THEME_KEY));
  } catch {
    return "system";
  }
}

/** Save the choice, set the look and tell canvases (they cannot read CSS variables) to re-read the tokens. */
export function applyTheme(pref: ThemePref): void {
  try {
    localStorage.setItem(THEME_KEY, pref);
  } catch {}
  const look = resolveTheme(pref, dark());
  document.documentElement.dataset.theme = look;
  paintChrome(look);
  document.dispatchEvent(new Event("theme"));
}

/** Follow the OS while the choice is "system". Returns the unsubscribe. */
export function watchSystemTheme(): () => void {
  const mq = matchMedia("(prefers-color-scheme: dark)");
  const on = () => storedTheme() === "system" && applyTheme("system");
  mq.addEventListener("change", on);
  return () => mq.removeEventListener("change", on);
}
