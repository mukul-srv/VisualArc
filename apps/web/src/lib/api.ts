import type { Floor } from "./project";
import type { SourceRef } from "./selection";
import type { FloorCandidate, SplitBody } from "./split";

// Thin client for the FastAPI backend. fetch is injectable so tests need no server.
// Calls are same-origin (`/api/*`): next.config.ts rewrites them to NEXT_PUBLIC_API_URL, so
// the session cookie is first-party.
export const API_BASE = "";

// A fix the engine derived; shown, never applied (the user confirms through the units choice or layer mapping).
export type Suggestion = { kind: "units" | "layer_role" | "gap_close" | "scale"; value: string; label: string };

// real size = size in the drawing's units x ratio; `units` set = a units correction, not a 1:N scale
export type DrawingScale = { ratio: number; source: "inferred" | "user_provided"; units: string | null };

export type Issue = {
  code: string;
  severity: "blocking" | "warning";
  message: string;
  sources: SourceRef[];
  suggestions?: Suggestion[];
};

export type Preflight = {
  upload_id: string;
  issues: Issue[];
  needs: ("units" | "scale")[]; // only what can never be defaulted
  scale?: DrawingScale | null; // set when the drawing was read at a sheet scale or in corrected units
  inventory: { layers: string[]; entity_counts: Record<string, number> };
  kind?: "ifc" | "pdf"; // pdf: nothing is read until the user confirms a scale (convertPdf)
  pages?: import("./pdf-scale").PdfPage[];
  // an IFC upload: no layers or units; one floor per storey is made by importIfc
  storeys?: { key: string; name: string; elevation: number | null }[];
  floor_candidates?: FloorCandidate[]; // >= 2: the user must confirm the floors (split step)
};

export type BuildingType = "residential" | "commercial";
export type Preset = {
  wall_height: number;
  ceiling_height: number;
  door_height: number;
  window_height: number;
  window_sill: number;
  floor_to_floor: number;
  slab_thickness?: number;
  roof_type?: string;
  roof_pitch?: number;
  stair_rise?: number;
  stair_run?: number;
  lintel_height?: number;
  railing_height?: number;
};
export type Presets = Record<BuildingType, Preset>;

export type GenerationParams = {
  upload_id: string;
  building_type?: BuildingType; // missing heights come from this type's preset, tagged as assumed
  wall_height?: number;
  ceiling_height?: number;
  units?: string;
  units_override?: boolean; // the units replace a header the user says is wrong
  scale_ratio?: number; // real size / drawing units; absent = worked out by the engine
  door_height?: number;
  window_height?: number;
  window_sill?: number;
  conventions?: { preset: string; mapping: Record<string, string> }; // default: the project's, else AIA
};

export type Failure = {
  ok: false;
  kind: "rejected" | "blocked" | "unauthorized" | "not_found" | "error";
  message: string;
  issues: Issue[];
};
export type Result<T> = ({ ok: true } & T) | Failure;
type Fetch = typeof fetch;

const UNREADABLE = "The server sent an unreadable answer.";

function detail(body: unknown, status: number): string {
  const d = (body as { detail?: unknown } | undefined)?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x: { msg?: string }) => x?.msg ?? "invalid").join("; ");
  return `server returned ${status}`;
}

/** A JSON reply re-wrapped as `{key: body}` for `send`; a body that is not JSON stays unreadable (send reports it), an error reply passes through. */
export async function wrapJson(res: Response, key: string): Promise<Response> {
  if (!res.ok) return res;
  try {
    return new Response(JSON.stringify({ [key]: await res.json() }));
  } catch {
    return new Response("");
  }
}

export async function send<T>(call: () => Promise<Response>): Promise<Result<T>> {
  let res: Response;
  try {
    res = await call();
  } catch {
    return {
      ok: false,
      kind: "error",
      message: "Cannot reach the API. Is the backend running?",
      issues: [],
    };
  }
  const body = await res.json().catch(() => undefined); // a proxy error page or an empty body is not JSON
  if (res.ok) {
    if (body === undefined) return { ok: false, kind: "error", message: UNREADABLE, issues: [] };
    return { ok: true, ...body };
  }
  if (res.status === 409) {
    if (!body || typeof body !== "object") return { ok: false, kind: "blocked", message: UNREADABLE, issues: [] };
    return { ok: false, kind: "blocked", message: typeof body.detail === "string" ? body.detail : "The change was blocked.", issues: Array.isArray(body.issues) ? body.issues : [] };
  }
  const kind = res.status === 422 || res.status === 413 ? "rejected" : res.status === 401 ? "unauthorized" : res.status === 404 ? "not_found" : "error";
  return { ok: false, kind, message: detail(body, res.status), issues: [] };
}

/** A rejected upload says which file, what is accepted and what to do next (the server text names only "the uploaded file"). */
const rejectedUpload = (r: Result<Preflight>, name?: string): Result<Preflight> => {
  if (r.ok || r.kind !== "rejected") return r;
  const file = name ? `"${name}"` : "the file";
  // the server's DXF reader says "not a DXF file" for anything it cannot parse, which contradicts the accepted list
  if (/not a DXF file/i.test(r.message)) return { ...r, message: `${file} is not a supported floor plan file. Use DXF, DWG, IFC or PDF. Choose a floor plan file.` };
  const why = r.message.replace(/the uploaded file/g, file).replace(/\.$/, "");
  return { ...r, message: `Could not read ${file}: ${why}. Accepted file types: DXF, DWG, IFC or PDF. Choose a floor plan file.` };
};

export const uploadDxf = async (file: Blob & { name?: string }, f: Fetch = fetch) =>
  rejectedUpload(await send<Preflight>(() =>
    // the file name is only for display (the default name of a standalone model)
    f(`${API_BASE}/api/v1/uploads${file.name ? `?filename=${encodeURIComponent(file.name)}` : ""}`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/octet-stream" },
      body: file,
    }),
  ), file.name);

/** One page of an uploaded PDF as the upload's DXF, at the scale the user confirmed; answers like uploadDxf. */
export const convertPdf = (uploadId: string, body: import("./pdf-scale").PdfBody, f: Fetch = fetch) =>
  send<Preflight>(() => post(`/uploads/${uploadId}/pdf`, body, f));

/** An uploaded IFC as a project, one floor per storey (values come from the file). */
export const importIfc = (uploadId: string, projectName: string, f: Fetch = fetch) =>
  send<{ project_id: string; issues: Issue[] }>(() => post(`/uploads/${uploadId}/ifc`, { project_name: projectName }, f));

export const generate = (params: GenerationParams, f: Fetch = fetch) =>
  send<{ generation_id: string; issues: Issue[] }>(() =>
    f(`${API_BASE}/api/v1/generations`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    }),
  );

const post = (path: string, body: unknown, f: Fetch) =>
  f(`${API_BASE}/api/v1${path}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const createProject = (name: string, f: Fetch = fetch) =>
  send<{ project_id: string }>(() => post("/projects", { name }, f));

export type FloorParams = GenerationParams & { floor_name: string; elevation?: number }; // empty: assumed
export const splitUpload = (uploadId: string, body: SplitBody, f: Fetch = fetch) =>
  send<{ project_id: string; floors: { key: string; floor: Floor; generation_id: string; issues: Issue[] }[]; issues: Issue[] }>(() =>
    post(`/uploads/${uploadId}/split`, body, f),
  );

export const getPresets = (f: Fetch = fetch) =>
  send<{ presets: Presets }>(async () => {
    const res = await f(`${API_BASE}/api/v1/presets`, { credentials: "include" });
    return wrapJson(res, "presets");
  });

export const getProject = (projectId: string, f: Fetch = fetch, version?: number, share?: string | null) =>
  send<{ manifest: unknown }>(async () => {
    const q = new URLSearchParams();
    if (version !== undefined) q.set("version", String(version));
    if (share) q.set("share", share);
    const res = await f(`${API_BASE}/api/v1/projects/${projectId}${q.size ? `?${q}` : ""}`, { credentials: "include" });
    // wrap so the shared `send` can spread it; the caller validates with parseManifest
    return wrapJson(res, "manifest");
  });

export const glbUrl = (generationId: string, share?: string | null) =>
  `${API_BASE}/api/v1/generations/${generationId}/artifacts/glb${share ? `?share=${encodeURIComponent(share)}` : ""}`;
/** OBJ or IFC download of a project (all floors) or a standalone generation. */
export const exportUrl = (target: { project: string } | { generation: string }, fmt: "obj" | "ifc", share?: string | null) =>
  `${API_BASE}/api/v1/${"project" in target ? `projects/${target.project}` : `generations/${target.generation}`}/export/${fmt}${share ? `?share=${encodeURIComponent(share)}` : ""}`;
/** The canonical JSON of a generation, from its GLB url (same id, other artifact). */
export const canonicalUrl = (glb: string) => glb.replace("/artifacts/glb", "/artifacts/canonical");
export const isGenerationId = (s: string) => /^[0-9a-f]{32}$/.test(s);
