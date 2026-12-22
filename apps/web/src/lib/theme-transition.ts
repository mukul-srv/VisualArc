// Theme switch that eases instead of snapping, in ~THEME_MS. Preferred: a View Transition, the new look revealed as a circle
// growing from the toggle (it covers the WebGL canvas too, whose pixels cannot be styled). Without the API: the colour tokens
// are registered properties (styles/tokens.css), so `html[data-theming]` lets the whole page cross-fade through them.
// prefers-reduced-motion: no animation at all.
export const THEME_MS = 400;
const EASE = "cubic-bezier(.65, 0, .35, 1)";

let run = 0; // the latest switch owns data-theming: an older one's cleanup must not cut a newer one short

export type Point = { x: number; y: number };

/** Radius of the circle from `at` that reaches the farthest corner of a w x h window. */
export const revealRadius = (at: Point, w: number, h: number) => Math.hypot(Math.max(at.x, w - at.x), Math.max(at.y, h - at.y));

/** Run `change` (it sets the new look synchronously) with the transition. `at`: where the reveal starts (default: the centre). */
export function transitionTheme(change: () => void, at?: Point): void {
  const root = document.documentElement;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return change();
  const me = ++run;
  const clear = () => me === run && root.removeAttribute("data-theming");
  const fade = () => {
    root.setAttribute("data-theming", "");
    change();
    setTimeout(clear, THEME_MS + 50);
  };
  if (!document.startViewTransition) return fade();
  const from = at ?? { x: innerWidth / 2, y: innerHeight / 2 };
  const r = revealRadius(from, innerWidth, innerHeight);
  root.setAttribute("data-theming", "vt"); // scopes the pseudo-element rules in styles/motion.css
  let vt: ViewTransition;
  try {
    vt = document.startViewTransition(change);
  } catch {
    return fade();
  }
  vt.ready
    .then(() => root.animate({ clipPath: [`circle(0px at ${from.x}px ${from.y}px)`, `circle(${r}px at ${from.x}px ${from.y}px)`] }, { duration: THEME_MS, easing: EASE, pseudoElement: "::view-transition-new(root)" }))
    .catch(() => {}); // skipped transition (hidden tab): the change already happened
  vt.finished.finally(clear).catch(() => {}); // a skipped transition rejects; clear still ran
}
