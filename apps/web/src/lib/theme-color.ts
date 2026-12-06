/** A design token as a colour string, for canvases (2D and WebGL), which cannot read CSS variables.
 *  Only call it in the browser; tokens are defined in styles/tokens.css. */
export function themeColor(name: string, fallback = "#808080"): string {
  return getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim() || fallback;
}
