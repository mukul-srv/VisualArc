// Starred and recently opened projects, kept per user in localStorage. Pure but for the storage passed in.
// Only ids are stored: what is shown comes from the current project list, so a deleted or unshared project never lingers.
import type { ProjectSummary } from "./projects";

export type Visits = Record<string, number>; // project id -> last opened (ms)

export const starsKey = (userId: string) => `va.stars.${userId}`;
export const recentKey = (userId: string) => `va.recent.${userId}`;
const MAX_VISITS = 50;

function read(key: string, storage?: Storage): unknown {
  try {
    return JSON.parse((storage ?? localStorage).getItem(key) ?? "null");
  } catch {
    return null; // corrupt or blocked storage: start empty
  }
}

/** False when the browser refused: the caller says so, or the choice would just vanish later. */
export function save(key: string, value: unknown, storage?: Storage): boolean {
  try {
    (storage ?? localStorage).setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false; // full or blocked
  }
}

/** What storage holds now (another browser tab may have written since), or `current` when it cannot be read. */
export function fresh<T>(key: string, current: T, load: () => T, storage?: Storage): T {
  try {
    (storage ?? localStorage).getItem(key);
  } catch {
    return current;
  }
  return load();
}

export function loadStars(userId: string, storage?: Storage): string[] {
  const v = read(starsKey(userId), storage);
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
}

export function loadVisits(userId: string, storage?: Storage): Visits {
  const v = read(recentKey(userId), storage);
  if (!v || typeof v !== "object" || Array.isArray(v)) return {};
  return Object.fromEntries(Object.entries(v).filter(([, t]) => typeof t === "number"));
}

export const toggleStar = (stars: string[], id: string): string[] => (stars.includes(id) ? stars.filter((x) => x !== id) : [...stars, id]);

export const visit = (v: Visits, id: string, now: number): Visits =>
  Object.fromEntries(Object.entries({ ...v, [id]: now }).sort((a, b) => b[1] - a[1]).slice(0, MAX_VISITS));

export const starred = (projects: ProjectSummary[], stars: string[]) => projects.filter((p) => stars.includes(p.id));

/** The projects last opened or changed, newest first. */
export function recent(projects: ProjectSummary[], visits: Visits, limit = 5): ProjectSummary[] {
  const at = (p: ProjectSummary) => Math.max(Date.parse(p.updated_at) || 0, visits[p.id] ?? 0);
  return [...projects].sort((a, b) => at(b) - at(a)).slice(0, limit);
}
