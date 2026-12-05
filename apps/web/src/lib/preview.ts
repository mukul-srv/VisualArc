import { getProject } from "./api";
import { overlayBounds, getPlanOverlay, wallCorners, type OverlayData } from "./overlay";
import { parseManifest, sortFloors } from "./project";

/** Linework of one floor as SVG path data in plan mm (y flipped so plan up is screen up). */
export type Preview = { viewBox: string; walls: string; openings: string; size: number };

export function previewOf(d: OverlayData): Preview | null {
  const b = overlayBounds({ ...d, source: { ...d.source, segments: [] } });
  if (!b || !d.model.walls.length) return null;
  const w = b.maxX - b.minX, h = b.maxY - b.minY, pad = Math.max(w, h) * 0.06;
  const line = (pts: [number, number][]) => "M" + pts.map(([x, y]) => `${x} ${-y}`).join("L");
  return {
    viewBox: `${b.minX - pad} ${-b.maxY - pad} ${w + 2 * pad} ${h + 2 * pad}`,
    walls: d.model.walls.map((x) => line(wallCorners(x)) + "Z").join(""),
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

/** The lowest floor's walls and openings, cached per project and version. Failures are not cached. */
export function planPreview(projectId: string, version: number): Promise<Preview | null> {
  const key = `${projectId}:${version}`;
  let got = cache.get(key);
  if (!got) {
    got = run(async () => {
      const r = await getProject(projectId);
      const floor = r.ok ? sortFloors(parseManifest(r.manifest)?.floors ?? [])[0] : undefined;
      const o = floor ? await getPlanOverlay(projectId, floor.id) : null;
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
