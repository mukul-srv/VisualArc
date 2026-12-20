import { useSyncExternalStore } from "react";

// Log of generation jobs started from this page, fed by lib/jobs.ts: the shell's Jobs panel and status bar read it.
export type JobEntry = { id: number; label: string; stage: string; progress: number; ahead?: number | null; state: "running" | "succeeded" | "failed"; error: string | null; toastDismissed?: boolean };

const MAX = 20;
let jobs: JobEntry[] = []; // newest first; replaced (never mutated) so useSyncExternalStore sees changes
let nextId = 1;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());
const update = (id: number, p: Partial<JobEntry>) => {
  jobs = jobs.map((j) => (j.id === id ? { ...j, ...p } : j));
  emit();
};

export function startJob(label: string): number {
  const id = nextId++;
  jobs = [{ id, label, stage: "queued", progress: 0, state: "running" as const, error: null }, ...jobs].slice(0, MAX);
  emit();
  return id;
}
export const progressJob = (id: number, stage: string, progress: number, ahead?: number | null) => update(id, { stage, progress, ahead });
export const finishJob = (id: number, error: string | null) => update(id, error === null ? { state: "succeeded", stage: "done", progress: 100 } : { state: "failed", error });
export const clearFinishedJobs = () => {
  jobs = jobs.filter((j) => j.state === "running");
  emit();
};
export const resetJobs = () => {
  jobs = [];
  emit();
};

/** Finished jobs still to be announced. Dismissal lives here, so a remounted shell does not announce one twice. */
export const toastsOf = (list: readonly JobEntry[]) => list.filter((j) => j.state !== "running" && !j.toastDismissed);
export const dismissToast = (id: number) => update(id, { toastDismissed: true });

let owner: string | null = null;
/** Another user signing in on this page must not see the previous one's jobs. */
export function claimJobs(userId: string) {
  if (owner !== null && owner !== userId) resetJobs();
  owner = userId;
}

export const getJobs = (): readonly JobEntry[] => jobs;
const subscribe = (cb: () => void) => {
  listeners.add(cb);
  return () => listeners.delete(cb);
};
const EMPTY: readonly JobEntry[] = [];
export const useJobs = () => useSyncExternalStore(subscribe, getJobs, () => EMPTY);
