import { API_BASE, send, type FloorParams, type GenerationParams, type Issue, type Failure, type Result, type DrawingScale } from "./api";
import { finishJob, progressJob, startJob } from "./job-store";
import type { OverlayData } from "./overlay";
import type { Floor } from "./project";

// Generation jobs: start one, poll its status, resolve with the same shape the synchronous
// endpoints return so callers need no special cases.
export type JobStatus = {
  status: "queued" | "running" | "succeeded" | "failed";
  stage: string;
  progress: number;
  ahead?: number | null; // jobs queued or running before this one, while it waits
  error: string | null;
  result: ({ issues?: Issue[] } & Record<string, unknown>) | null;
};
export type JobProgress = { stage: string; progress: number };
type Fetch = typeof fetch;

export const STAGE_LABEL: Record<string, string> = {
  queued: "Queued",
  parsing: "Reading the DXF",
  "building-model": "Building the model",
  exporting: "Exporting the 3D model",
  done: "Done",
  unwrapping: "Unwrapping the scene",
  "baking-day": "Baking day light",
  "baking-evening": "Baking evening light",
};

/** "Queued (2 ahead)" while waiting, else the stage label with its percent. */
export const stageText = (j: { stage: string; progress: number; ahead?: number | null }) =>
  j.stage === "queued" && j.ahead ? `${STAGE_LABEL.queued} (${j.ahead} ahead)` : `${STAGE_LABEL[j.stage] ?? j.stage} (${j.progress}%)`;

const POLL_RETRIES = 4;
const POLL_TIMEOUT_MS = 10 * 60 * 1000;
const url = (p: string) => `${API_BASE}/api/v1/jobs${p}`;

async function poll<T>(
  jobId: number,
  start: () => Promise<Response>,
  onProgress: ((p: JobProgress) => void) | undefined,
  f: Fetch,
  intervalMs: number,
  timeoutMs = POLL_TIMEOUT_MS,
  signal?: AbortSignal,
): Promise<Result<T>> {
  const started = await send<{ job_id: string }>(start);
  if (!started.ok) return started;
  const deadline = Date.now() + timeoutMs;
  let errors = 0;
  for (;;) {
    let code = 0; // stays 0 when the request never got a response
    const polled = await send<JobStatus>(async () => {
      const res = await f(url(`/${started.job_id}`), { credentials: "include" });
      code = res.status;
      return res;
    });
    if (!polled.ok) {
      // transient poll errors (network blip, 5xx) are retried; 401/404 and the like are final
      if ((code !== 0 && code < 500) || ++errors > POLL_RETRIES) return polled;
    } else {
      errors = 0;
      progressJob(jobId, polled.stage, polled.progress, polled.ahead);
      if (!signal?.aborted) onProgress?.({ stage: polled.stage, progress: polled.progress });
      if (polled.status === "succeeded") return { ok: true, ...(polled.result as object) } as Result<T>;
      if (polled.status === "failed") {
        const issues = polled.result?.issues ?? [];
        return { ok: false, kind: issues.length ? "blocked" : "error", message: polled.error ?? "job failed", issues } as Failure;
      }
    }
    if (Date.now() > deadline)
      return { ok: false, kind: "error", message: "Timed out waiting for the job. It may still finish; check the project later.", issues: [] };
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}

async function run<T>(label: string, start: () => Promise<Response>, onProgress: ((p: JobProgress) => void) | undefined, f: Fetch, intervalMs: number, timeoutMs = POLL_TIMEOUT_MS, signal?: AbortSignal): Promise<Result<T>> {
  const id = startJob(label);
  try {
    const r = await poll<T>(id, start, onProgress, f, intervalMs, timeoutMs, signal);
    finishJob(id, r.ok ? null : r.message);
    return r;
  } catch (e) {
    finishJob(id, e instanceof Error ? e.message : "job failed"); // a throw must not leave the job "running" forever
    throw e;
  }
}

const startReq = (method: "POST" | "PUT") => (path: string, body: unknown, f: Fetch) => () =>
  f(url(path), { method, credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const startPost = startReq("POST");

export const generateJob = (params: GenerationParams, onProgress?: (p: JobProgress) => void, f: Fetch = fetch, intervalMs = 500, signal?: AbortSignal) =>
  run<{ generation_id: string; issues: Issue[] }>("Generate model", startPost("/generations", params, f), onProgress, f, intervalMs, undefined, signal);

export const changeParametersJob = (projectId: string, values: Record<string, number | string | null | Record<string, number>>, onProgress?: (p: JobProgress) => void, f: Fetch = fetch, intervalMs = 500, signal?: AbortSignal) =>
  run<{ version: number; issues: Issue[] }>("Change parameters", startPost(`/projects/${projectId}/parameters`, values, f), onProgress, f, intervalMs, undefined, signal);

export const addFloorJob = (projectId: string, params: FloorParams, onProgress?: (p: JobProgress) => void, f: Fetch = fetch, intervalMs = 500, signal?: AbortSignal) =>
  run<{ floor: Floor; generation_id: string; issues: Issue[] }>("Add floor", startPost(`/projects/${projectId}/floors`, params, f), onProgress, f, intervalMs, undefined, signal);

// Guided review: nothing is stored; the result is per floor issues, stats and the plan overlay.
export type DraftFloor = {
  key: string | null;
  name: string | null;
  issues: Issue[];
  stats: { walls: number; openings: number; rooms: number; area: number } | null; // area in mm2
  overlay: Omit<OverlayData, "floor_id"> | null;
  scale?: DrawingScale | null;
};
export type DraftResult = { floors: DraftFloor[]; blocking: boolean };
export type DraftBody = Omit<GenerationParams, "upload_id"> & { floors?: unknown[]; conventions?: unknown };

export const draftJob = (uploadId: string, body: DraftBody, onProgress?: (p: JobProgress) => void, f: Fetch = fetch, intervalMs = 500, signal?: AbortSignal) =>
  run<DraftResult>("Review upload", startPost(`/uploads/${uploadId}/draft`, body, f), onProgress, f, intervalMs, undefined, signal);

/** Replace a floor's edits (the full ordered list) and regenerate that floor. A blocking edit comes back as a failed
 *  job with its issues (kind "blocked"); nothing is saved then. */
export const saveEditsJob = (projectId: string, floorId: string, edits: unknown[], onProgress?: (p: JobProgress) => void, f: Fetch = fetch, intervalMs = 500, signal?: AbortSignal, base?: string[]) =>
  run<{ version: number; issues: Issue[] }>("Save plan edits", startReq("PUT")(`/projects/${projectId}/floors/${floorId}/edits`, { edits, base }, f), onProgress, f, intervalMs, undefined, signal);

const BAKE_TIMEOUT_MS = 45 * 60 * 1000; // a CPU bake can take minutes, and waits behind other bakes

/** Upload a furnished scene (binary glTF) and wait for its light bake. */
export const bakeJob = (generationId: string, key: string, glb: ArrayBuffer, onProgress?: (p: JobProgress) => void, f: Fetch = fetch, intervalMs = 2000, signal?: AbortSignal) =>
  run<{ key: string }>("Bake lighting", () => f(url(`/generations/${generationId}/bake?key=${key}`), { method: "POST", credentials: "include", headers: { "Content-Type": "application/octet-stream" }, body: glb }), onProgress, f, intervalMs, BAKE_TIMEOUT_MS, signal);
