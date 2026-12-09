// Surroundings layout (plot, path, boundary, planting) as pure rules on plan-plane rectangles (viewer
// metres: x, z). No DOM, no three.js: the scene is built from this in surroundings.ts. It is an
// illustration by rule, never source geometry, and it never touches the model.
export type Rect = { x0: number; z0: number; x1: number; z1: number };
export type Side = "x0" | "x1" | "z0" | "z1";
export type Door = { x: number; z: number };
export type Entrance = { x: number; z: number; side: Side };
export type Plant = { x: number; z: number; kind: "tree" | "shrub"; scale: number };
export type Layout = { plot: Rect; entrance: Entrance | null; path: Rect | null; walls: Rect[]; plants: Plant[] };

export const SITE = {
  pathWidth: 1.2,
  gateWidth: 1.6,
  wallThickness: 0.25,
  minSetback: 4,
  maxSetback: 7,
  inset: 1.3, // planting centre from the boundary
  clear: 1.1, // planting centre from the footprint
  pathClear: 0.9, // planting centre from the path edge
};

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** Setback (m) from the larger footprint side: a quarter of it, within 4 to 7 m. */
export const setbackFor = (foot: Rect) => clamp(Math.max(foot.x1 - foot.x0, foot.z1 - foot.z0) * 0.25, SITE.minSetback, SITE.maxSetback);

export const plotOf = (foot: Rect, setback = setbackFor(foot)): Rect => ({ x0: foot.x0 - setback, z0: foot.z0 - setback, x1: foot.x1 + setback, z1: foot.z1 + setback });

const inside = (r: Rect, x: number, z: number, m = 0) => x > r.x0 - m && x < r.x1 + m && z > r.z0 - m && z < r.z1 + m;

/** The exterior door closest to the plot edge, with the edge it faces; null when there is none. */
export function pickEntrance(doors: Door[], plot: Rect): Entrance | null {
  let best: Entrance | null = null;
  let bestD = Infinity;
  for (const d of doors) {
    const gaps: [Side, number][] = [["x0", d.x - plot.x0], ["x1", plot.x1 - d.x], ["z0", d.z - plot.z0], ["z1", plot.z1 - d.z]];
    for (const [side, gap] of gaps) if (gap >= 0 && gap < bestD) {
      bestD = gap;
      best = { x: d.x, z: d.z, side };
    }
  }
  return best;
}

const along = (side: Side) => side === "x0" || side === "x1"; // the path runs along x

/** The paved strip from the door straight out to the plot edge. */
export function pathOf(e: Entrance, plot: Rect): Rect {
  const h = SITE.pathWidth / 2;
  if (along(e.side)) return e.side === "x0" ? { x0: plot.x0, x1: e.x, z0: e.z - h, z1: e.z + h } : { x0: e.x, x1: plot.x1, z0: e.z - h, z1: e.z + h };
  return e.side === "z0" ? { x0: e.x - h, x1: e.x + h, z0: plot.z0, z1: e.z } : { x0: e.x - h, x1: e.x + h, z0: e.z, z1: plot.z1 };
}

/** Boundary wall boxes along the plot edge, with a gate gap where the path leaves. */
export function boundaryOf(plot: Rect, e: Entrance | null): Rect[] {
  const t = SITE.wallThickness / 2;
  const edges: [Side, Rect][] = [
    ["z0", { x0: plot.x0 - t, x1: plot.x1 + t, z0: plot.z0 - t, z1: plot.z0 + t }],
    ["z1", { x0: plot.x0 - t, x1: plot.x1 + t, z0: plot.z1 - t, z1: plot.z1 + t }],
    ["x0", { x0: plot.x0 - t, x1: plot.x0 + t, z0: plot.z0 + t, z1: plot.z1 - t }],
    ["x1", { x0: plot.x1 - t, x1: plot.x1 + t, z0: plot.z0 + t, z1: plot.z1 - t }],
  ];
  const g = SITE.gateWidth / 2;
  return edges.flatMap(([side, r]) => {
    if (!e || e.side !== side) return [r];
    const [a, b] = along(side) ? [e.z - g, e.z + g] : [e.x - g, e.x + g];
    const lo: Rect = along(side) ? { ...r, z1: Math.min(r.z1, a) } : { ...r, x1: Math.min(r.x1, a) };
    const hi: Rect = along(side) ? { ...r, z0: Math.max(r.z0, b) } : { ...r, x0: Math.max(r.x0, b) };
    return [lo, hi].filter((s) => s.x1 - s.x0 > 1e-6 && s.z1 - s.z0 > 1e-6);
  });
}

/** Deterministic size variation in 0.85..1.15 (no Math.random: the same plot always plants alike). */
const vary = (i: number) => 0.85 + (((i * 2654435761) >>> 0) % 1000) / 1000 * 0.3;

/** Trees at the corners, shrubs along the front and the sides; none within the footprint or on the path. */
export function plantingOf(plot: Rect, foot: Rect, e: Entrance | null, path: Rect | null): Plant[] {
  const m = SITE.inset;
  const [x0, x1, z0, z1] = [plot.x0 + m, plot.x1 - m, plot.z0 + m, plot.z1 - m];
  const mid = (a: number, b: number, f: number) => a + (b - a) * f;
  const front: Side = e?.side ?? "z1";
  const cand: Omit<Plant, "scale">[] = [
    { x: x0, z: z0, kind: "tree" }, { x: x1, z: z0, kind: "tree" }, { x: x0, z: z1, kind: "tree" }, { x: x1, z: z1, kind: "tree" },
    ...[0.2, 0.8].map((f) => (along(front) ? { x: front === "x0" ? x0 : x1, z: mid(z0, z1, f), kind: "shrub" as const } : { x: mid(x0, x1, f), z: front === "z0" ? z0 : z1, kind: "shrub" as const })),
    { x: mid(x0, x1, 0.5), z: front === "z0" ? z1 : z0, kind: "shrub" }, // the back
    { x: x0, z: mid(z0, z1, 0.5), kind: "shrub" }, { x: x1, z: mid(z0, z1, 0.5), kind: "shrub" },
  ];
  const pathBox = path && { x0: path.x0 - SITE.pathClear, x1: path.x1 + SITE.pathClear, z0: path.z0 - SITE.pathClear, z1: path.z1 + SITE.pathClear };
  const seen = new Set<string>();
  return cand
    .filter((c) => inside(plot, c.x, c.z) && !inside(foot, c.x, c.z, SITE.clear) && !(pathBox && inside(pathBox, c.x, c.z)))
    .filter((c) => !seen.has(`${c.x.toFixed(2)},${c.z.toFixed(2)}`) && seen.add(`${c.x.toFixed(2)},${c.z.toFixed(2)}`))
    .map((c, i) => ({ ...c, scale: vary(i + 1) }));
}

/** The whole layout for a footprint (the building's plan bounds) and its exterior doors. */
export function layoutOf(foot: Rect, doors: Door[]): Layout {
  const plot = plotOf(foot);
  const entrance = pickEntrance(doors, plot);
  const path = entrance && pathOf(entrance, plot);
  return { plot, entrance, path, walls: boundaryOf(plot, entrance), plants: plantingOf(plot, foot, entrance, path) };
}
