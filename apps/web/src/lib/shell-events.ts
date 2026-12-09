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

// Share buttons and File > Share… ask the shell to open its share dialog for a project.
const SHARE = "va:share";
export const emitShare = (projectId: string) => window.dispatchEvent(new CustomEvent(SHARE, { detail: projectId }));
export function onShare(cb: (projectId: string) => void): () => void {
  const h = (e: Event) => cb((e as CustomEvent<string>).detail);
  window.addEventListener(SHARE, h);
  return () => window.removeEventListener(SHARE, h);
}

// The viewer's "Open model sheet" and lighting entries ask the shell to show its inspector.
const INSPECTOR = "va:open-inspector";
export const emitOpenInspector = () => window.dispatchEvent(new Event(INSPECTOR));
export function onOpenInspector(cb: () => void): () => void {
  window.addEventListener(INSPECTOR, cb);
  return () => window.removeEventListener(INSPECTOR, cb);
}
