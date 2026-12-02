// Tells the Explorer and open project tabs that projects, floors or models changed (rename, delete, add floor, plan saved).
const EVENT = "va:projects-changed";
export const emitProjectsChanged = () => window.dispatchEvent(new Event(EVENT));
export function onProjectsChanged(cb: () => void): () => void {
  window.addEventListener(EVENT, cb);
  return () => window.removeEventListener(EVENT, cb);
}
