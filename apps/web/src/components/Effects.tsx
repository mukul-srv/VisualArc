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
    // a full-page navigation keeps the old page on screen: show the loader if the next one is slow
    let slow = 0;
    const leave = (e: MouseEvent) => {
      const a = (e.target as Element).closest?.<HTMLAnchorElement>("a[href]");
      if (!a || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      if (a.target || a.hasAttribute("download") || a.origin !== location.origin || a.pathname === location.pathname) return;
      slow = window.setTimeout(() => document.documentElement.classList.add("leaving"), 400);
    };
    const back = () => { clearTimeout(slow); document.documentElement.classList.remove("leaving"); };
    window.addEventListener("click", leave);
    window.addEventListener("pageshow", back);
    document.addEventListener("click", hit, true);
    document.addEventListener("animationend", done, true);
    window.addEventListener("resize", queue);
    queue();
    return () => {
      seen.disconnect();
      back();
      window.removeEventListener("click", leave);
      window.removeEventListener("pageshow", back);
      cancelAnimationFrame(frame);
      document.removeEventListener("click", hit, true);
      document.removeEventListener("animationend", done, true);
      window.removeEventListener("resize", queue);
    };
  }, []);
  return null;
}
