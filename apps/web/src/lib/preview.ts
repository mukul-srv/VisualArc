import { canonicalUrl, getProject, glbUrl } from "./api";
import { fetchCanonical } from "./canonical";
import { overlayBounds, getPlanOverlay, wallCorners, type OverlayData } from "./overlay";
import { parseManifest, sortFloors } from "./project";

/** Linework of one floor as SVG path data in plan mm (y flipped so plan up is screen up). */
export type Preview = { viewBox: string; walls: string; openings: string; size: number };

export function previewOf(d: OverlayData): Preview | null {
  if (!d.model.walls.length) return null;
  // walls stop short of their corners: the junction polygons close them
  const polys = [...d.model.walls.map(wallCorners), ...d.model.junctions];
  const drawn = [...d.model.boundaries, ...polys.map((polygon) => ({ polygon, inferred: false }))];
  const b = overlayBounds({ ...d, source: { ...d.source, segments: [] }, model: { ...d.model, boundaries: drawn } })!;
  const w = b.maxX - b.minX, h = b.maxY - b.minY, pad = Math.max(w, h) * 0.06;
  const line = (pts: [number, number][]) => "M" + pts.map(([x, y]) => `${x} ${-y}`).join("L");
  // one winding, so overlaps never punch holes
  const solid = polys.map((q) => {
    const area = q.reduce((a, [x, y], i) => a + x * q[(i + 1) % q.length][1] - q[(i + 1) % q.length][0] * y, 0);
    return line(area < 0 ? [...q].reverse() : q) + "Z";
  });
  return {
    viewBox: `${b.minX - pad} ${-b.maxY - pad} ${w + 2 * pad} ${h + 2 * pad}`,
    walls: solid.join(""),
    openings: d.model.openings.map((o) => line([o.start, o.end])).join(""),
    size: Math.max(w, h) + 2 * pad,
  };
}

/** At most `max` tasks at once; the rest wait their turn. */
export function limiter(max: number) {
  let running = 0;
  const waiting: (() => void)[] = [];
  return async <T>(task: () => Promise<T>): Promise<T> => {
    if (running >= max) await new Promise<void>((go) => waiting.push(go));
    else running++;
    try {
      return await task();
    } finally {
      const next = waiting.shift();
      if (next) next(); // the slot passes straight to the next one
      else running--;
    }
  };
}

const run = limiter(4);
const cache = new Map<string, Promise<Preview | null>>();

/** One floor's walls and openings (default: the lowest), cached per project, version and floor. Failures are not cached. */
export function planPreview(projectId: string, version: number | string, floorId?: string): Promise<Preview | null> {
  const key = `${projectId}:${version}:${floorId ?? ""}`;
  let got = cache.get(key);
  if (!got) {
    got = run(async () => {
      const r = await getProject(projectId);
      const floors = r.ok ? sortFloors(parseManifest(r.manifest)?.floors ?? []) : [];
      const floor = floorId ? floors.find((f) => f.id === floorId) : floors[0];
      // an IFC floor has no source drawing to overlay: do not ask for its plan
      const walls = floor ? (await fetchCanonical(canonicalUrl(glbUrl(floor.generation_id))))?.buildings?.[0]?.floors?.[0]?.walls as { sources?: { format: string }[] }[] | undefined : undefined;
      const ifc = !!walls?.some((w) => w.sources?.[0]?.format === "ifc");
      const o = floor && !ifc ? await getPlanOverlay(projectId, floor.id) : null;
      const preview = o?.ok ? previewOf(o.overlay) : null;
      if (!preview) cache.delete(key);
      return preview;
    }).catch(() => {
      cache.delete(key);
      return null;
    });
    cache.set(key, got);
  }
  return got;
}
