// Tells the Explorer and open project tabs that projects, floors or models changed (rename, delete, add floor, plan saved).
const EVENT = "va:projects-changed";
export const emitProjectsChanged = () => window.dispatchEvent(new Event(EVENT));
export function onProjectsChanged(cb: () => void): () => void {
  window.addEventListener(EVENT, cb);
  return () => window.removeEventListener(EVENT, cb);
}

// A comment was posted, or who may comment changed: a shown comment list re-reads.
const COMMENTS = "va:comments-changed";
export const emitCommentsChanged = () => window.dispatchEvent(new Event(COMMENTS));
export function onCommentsChanged(cb: () => void): () => void {
  window.addEventListener(COMMENTS, cb);
  return () => window.removeEventListener(COMMENTS, cb);
}

// Edit > Undo/Redo (and their shortcuts) go to the active plan editor, which listens only while its tab is active.
const EDIT = "va:edit-command";
export const emitEditCommand = (kind: "undo" | "redo") => window.dispatchEvent(new CustomEvent(EDIT, { detail: kind }));
export function onEditCommand(cb: (kind: "undo" | "redo") => void): () => void {
  const h = (e: Event) => cb((e as CustomEvent<"undo" | "redo">).detail);
  window.addEventListener(EDIT, h);
  return () => window.removeEventListener(EDIT, h);
}
