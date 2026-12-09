/** A design token as a colour string, for canvases (2D and WebGL), which cannot read CSS variables.
 *  Only call it in the browser; tokens are defined in styles/tokens.css. */
export function themeColor(name: string, fallback = "#808080"): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim() || fallback;
  return /^#[0-9a-f]{8}$/i.test(v) ? v.slice(0, 7) : v; // the CSS minifier writes rgba() as #rrggbbaa, which three.js rejects: drop the alpha
}
