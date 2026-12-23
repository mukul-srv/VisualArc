import { parseCheck, type CheckState } from "./findings";
import { trimTrailingSlashes } from "./slashes";
import { parseFurnishAs, type FurnishMap } from "./furnish-as";
import { parseFurniture, type FurnitureMap } from "./furniture-edits";
import { parseMaterials } from "./material-library";
import { parseLightingReport, type SiteLighting } from "./site-lighting";
import type { Measured } from "./selection";
import type { DrawingScale } from "./api";
import { parseViewpoints, type Viewpoint } from "./viewpoints";

// Pure project helpers (no DOM/three.js). The manifest comes from GET /api/v1/projects/{id}.
export type Floor = {
  id: string;
  name: string;
  elevation: Measured;
  generation_id: string;
  offset?: { x: number; y: number; unit: "mm"; source: "user_provided" | "defaulted" }; // manual plan offset (building assembly)
  scale?: DrawingScale; // absent: the drawing's units stand
  underlay?: unknown; // traced from a picture
};
export type Role = "owner" | "editor" | "viewer";

/** Which actions a role gets: viewers read, editors change content, only the owner shares/deletes. */
export const can = (role: Role) => ({
  edit: role !== "viewer",
  manage: role === "owner",
});
export type Manifest = { id: string; name: string; floors: Floor[]; check?: CheckState; role?: Role; materials?: Record<string, string>; lighting?: SiteLighting; lightingDropped?: number; furnish_as?: FurnishMap; furniture?: FurnitureMap; viewpoints?: Viewpoint[] }; // materials: "<floor>/<element>" -> library id

const HEX32 = /^[0-9a-f]{32}$/;
const PROVENANCES = ["source_extracted", "user_provided", "defaulted", "inferred", "user_modified"];

/** Validate an untrusted manifest; null when malformed (the viewer shows an error). */
export function parseManifest(x: unknown): Manifest | null {
  const m = x as Manifest | null;
  if (!m || typeof m.id !== "string" || typeof m.name !== "string" || !Array.isArray(m.floors)) return null;
  for (const f of m.floors) {
    if (
      !f ||
      typeof f.id !== "string" ||
      typeof f.name !== "string" ||
      !HEX32.test(f.generation_id) ||
      typeof f.elevation?.value !== "number" ||
      !PROVENANCES.includes(f.elevation.source)
    )
      return null;
  }
  const role = ["owner", "editor", "viewer"].includes(m.role as string) ? { role: m.role } : {};
  return { id: m.id, name: m.name, floors: m.floors, ...(m.floors.length ? { check: parseCheck(m.check) } : {}), ...role, ...(m.materials ? { materials: parseMaterials(m.materials) } : {}), ...lightingPart(m.lighting), ...(m.furnish_as ? { furnish_as: parseFurnishAs(m.furnish_as) } : {}), ...(m.furniture ? { furniture: parseFurniture(m.furniture) } : {}), ...(m.viewpoints ? { viewpoints: parseViewpoints(m.viewpoints) } : {}) };
}

const lightingPart = (x: unknown) => {
  if (!x) return {};
  const r = parseLightingReport(x);
  return { lighting: r.lighting, ...(r.dropped ? { lightingDropped: r.dropped } : {}) };
};

/** Lowest floor first; does not mutate the input. */
export const sortFloors = (floors: Floor[]): Floor[] =>
  [...floors].sort((a, b) => a.elevation.value - b.elevation.value);

export const viewerUrl = (projectId: string, floorId?: string, version?: number, share?: string | null) =>
  `/viewer?project=${encodeURIComponent(projectId)}` +
  (floorId ? `&floor=${encodeURIComponent(floorId)}` : "") +
  (version ? `&version=${version}` : "") +
  (share ? `&share=${encodeURIComponent(share)}` : "");

/** The floor to show: the requested one if present, else the lowest. */
export const pickFloor = (m: Manifest, floorId: string | null): Floor | null =>
  m.floors.find((f) => f.id === floorId) ?? sortFloors(m.floors)[0] ?? null;

/** "1 floor", "2 floors". */
export const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** The full read-only share URL: nothing after the token, so a pasted link never picks up punctuation. */
export const shareLink = (origin: string, projectId: string, token: string) => `${trimTrailingSlashes(origin)}${viewerUrl(projectId, undefined, undefined, token)}`;
