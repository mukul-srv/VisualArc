"use client";

import { useEffect } from "react";

/** Two page-wide micro-interactions, delegated so no component has to opt in twice:
 *  crop marks on a click, and the plate that slides to the selected tab of a [data-segmented] tablist. */
export default function Effects() {
  useEffect(() => {
    const still = matchMedia("(prefers-reduced-motion: reduce)");
    const hit = (e: Event) => {
      if (still.matches) return; // no animation would ever end and clear the mark
      const b = (e.target as Element).closest?.("button:not([role], [data-landing] *, :disabled), [data-button]");
      b?.setAttribute("data-hit", "");
    };
    const done = (e: AnimationEvent) => e.animationName === "crop-marks" && (e.target as Element).removeAttribute("data-hit");
    let frame = 0;
    const place = () => {
      frame = 0;
      for (const list of document.querySelectorAll<HTMLElement>("[data-segmented]")) {
        const tab = list.querySelector<HTMLElement>('[aria-selected="true"]');
        if (!tab?.offsetWidth) continue;
        list.style.setProperty("--px", `${tab.offsetLeft}px`);
        list.style.setProperty("--py", `${tab.offsetTop}px`);
        list.style.setProperty("--pw", `${tab.offsetWidth}px`);
        list.style.setProperty("--ph", `${tab.offsetHeight}px`);
        list.dataset.plate = "";
      }
    };
    const queue = () => { frame ||= requestAnimationFrame(place); };
    const seen = new MutationObserver(queue);
    seen.observe(document.body, { subtree: true, childList: true, attributeFilter: ["aria-selected", "hidden"] });
    document.addEventListener("click", hit, true);
    document.addEventListener("animationend", done, true);
    window.addEventListener("resize", queue);
    queue();
    return () => {
      seen.disconnect();
      cancelAnimationFrame(frame);
      document.removeEventListener("click", hit, true);
      document.removeEventListener("animationend", done, true);
      window.removeEventListener("resize", queue);
    };
  }, []);
  return null;
}
