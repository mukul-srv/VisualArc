import { API_BASE, send, wrapJson, type Result } from "./api";

// Client for the project/version endpoints (owner-only; other users' ids give 404).
export type ProjectSummary = { id: string; role?: string; name: string; floor_count: number; version: number; updated_at: string; thumbnail: string | null };
export type RecentGeneration = {
  generation_id: string;
  name: string | null; // a standalone model: the uploaded file name unless renamed
  created_at: string;
  project_id: string | null;
  project_name: string | null;
  floor_id: string | null;
  floor_name: string | null;
};
export type VersionInfo = { number: number; created_at: string; created_by: string | null; message: string; floor_count: number };

type Fetch = typeof fetch;
const url = (path: string) => `${API_BASE}/api/v1${path}`;
// `send` spreads a JSON object, so lists are wrapped as {items}; 204 becomes {}.
const listOf = <T,>(path: string, f: Fetch) =>
  send<{ items: T[] }>(async () => {
    const res = await f(url(path), { credentials: "include" });
    return wrapJson(res, "items");
  });
const call = (method: string, path: string, f: Fetch, body?: unknown) =>
  send<Record<string, unknown>>(async () => {
    const res = await f(url(path), {
      method,
      credentials: "include",
      ...(body === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });
    return res.status === 204 ? new Response("{}") : res;
  });

// Project parameters (ceiling height, slab thickness, roof...) with provenance; changing them is a job
// (lib/jobs.ts changeParametersJob) because every floor is regenerated.
export type ProjectParam = { value: number | string; unit: "mm" | "deg" | "none"; source: "user_provided" | "defaulted" };
export const getParameters = (pid: string, f: Fetch = fetch) => call("GET", `/projects/${pid}/parameters`, f);

const PAGE = 100; // the API default page size; keep in step with `list_projects`
// Pages until a short page, so a long list is never cut off silently.
export const listProjects = async (f: Fetch = fetch): Promise<Result<{ items: ProjectSummary[] }>> => {
  const items: ProjectSummary[] = [];
  for (let offset = 0; ; offset += PAGE) {
    const r = await listOf<ProjectSummary>(`/projects?limit=${PAGE}&offset=${offset}`, f);
    if (!r.ok) return r;
    items.push(...r.items);
    if (r.items.length < PAGE) return { ok: true, items };
  }
};
export const recentGenerations = (f: Fetch = fetch) => listOf<RecentGeneration>("/generations/recent", f);
export const listVersions = (pid: string, f: Fetch = fetch) => listOf<VersionInfo>(`/projects/${pid}/versions`, f);
export type VersionSnapshot = { floors: { id: string; name: string }[] } & Record<string, unknown>;
export type VersionChange = { path: string[]; kind: "added" | "removed" | "changed"; before?: unknown; after?: unknown };
export const getVersion = (pid: string, n: number, f: Fetch = fetch) =>
  send<VersionInfo & { snapshot: VersionSnapshot }>(() => f(url(`/projects/${pid}/versions/${n}`), { credentials: "include" }));
export const diffVersions = (pid: string, a: number, b: number, f: Fetch = fetch) =>
  send<{ from: VersionInfo; to: VersionInfo; changes: VersionChange[] }>(() => f(url(`/projects/${pid}/versions/${a}/diff/${b}`), { credentials: "include" }));
export const restoreVersion = (pid: string, n: number, f: Fetch = fetch) => call("POST", `/projects/${pid}/versions/${n}/restore`, f);
export const renameProject = (pid: string, name: string, f: Fetch = fetch) => call("PATCH", `/projects/${pid}`, f, { name });
export const renameFloor = (pid: string, floorId: string, name: string, f: Fetch = fetch) =>
  call("PATCH", `/projects/${pid}/floors/${floorId}`, f, { name });
export const removeFloor = (pid: string, floorId: string, f: Fetch = fetch) => call("DELETE", `/projects/${pid}/floors/${floorId}`, f);
export const saveAsProject = (generationId: string, name: string, f: Fetch = fetch) =>
  call("POST", "/projects/from-generation", f, { generation_id: generationId, name });
export const renameGeneration = (generationId: string, name: string, f: Fetch = fetch) =>
  call("PATCH", `/generations/${generationId}`, f, { name });
export const deleteGeneration = (generationId: string, f: Fetch = fetch) => call("DELETE", `/generations/${generationId}`, f);
export const deleteProject = (pid: string, f: Fetch = fetch) => call("DELETE", `/projects/${pid}`, f);

/** "2026-05-01T10:20:30+00:00" -> "2026-05-01 10:20 UTC" (stable across locales and SSR). */
export const shortDate = (iso: string) => `${iso.slice(0, 10)} ${iso.slice(11, 16)} UTC`;

// Sharing (owner only; the link token opens `/viewer?project=<id>&share=<token>` read-only).
export type Collaborator = { user_id: string; email: string; display_name: string; role: "viewer" | "editor"; can_comment: boolean };
export type AccessInfo = {
  collaborators: Collaborator[];
  invites: { email: string; role: "viewer" | "editor"; can_comment: boolean }[];
  comments_enabled: boolean;
  link_token: string | null;
  max_collaborators: number;
};
export const getAccess = (pid: string, f: Fetch = fetch) => call("GET", `/projects/${pid}/access`, f);
// canComment restricts viewers only; left out, the server keeps what it has (a new member: allowed).
export const grantAccess = (pid: string, email: string, role: "viewer" | "editor", f: Fetch = fetch, canComment?: boolean) =>
  call("PUT", `/projects/${pid}/access`, f, { email, role, can_comment: canComment });
export const setCommentsEnabled = (pid: string, enabled: boolean, f: Fetch = fetch) => call("PUT", `/projects/${pid}/comment-settings`, f, { enabled });
export const removeAccess = (pid: string, email: string, f: Fetch = fetch) =>
  call("DELETE", `/projects/${pid}/access?email=${encodeURIComponent(email)}`, f);
export const createLink = (pid: string, f: Fetch = fetch) => call("POST", `/projects/${pid}/link`, f);
export const revokeLink = (pid: string, f: Fetch = fetch) => call("DELETE", `/projects/${pid}/link`, f);
