/** A dialog React removes cannot animate out, so an inert copy of it plays the exit. Call from the
 *  effect cleanup that closes it; input and focus are free at once. */
export function leaveDialog(dialog: HTMLDialogElement | null) {
  // still connected = an effect re-run (React strict mode), not a removal
  if (!dialog || dialog.isConnected || !dialog.animate || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const copy = dialog.cloneNode(true) as HTMLDialogElement;
  for (const el of [copy, ...copy.querySelectorAll("[id], [role]")]) {
    el.removeAttribute("id");
    el.removeAttribute("role");
  }
  copy.setAttribute("open", "");
  copy.setAttribute("inert", "");
  copy.setAttribute("aria-hidden", "true");
  copy.className = "dialog-ghost";
  document.body.append(copy);
  copy.animate([{ opacity: 1, translate: "0 0" }, { opacity: 0, translate: "0 4px" }], { duration: 180, easing: "cubic-bezier(.5, 0, .75, 0)", fill: "forwards" })
    .finished.catch(() => {}).finally(() => copy.remove()); // a cancelled animation rejects; the ghost goes either way
}
