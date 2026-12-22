// Surroundings layout (plot, path, boundary, planting) as pure rules on plan-plane rectangles (viewer
// metres: x, z). No DOM, no three.js: the scene is built from this in surroundings.ts. It is an
// illustration by rule, never source geometry, and it never touches the model.
export type Rect = { x0: number; z0: number; x1: number; z1: number };
export type Side = "x0" | "x1" | "z0" | "z1";
export type Door = { x: number; z: number };
export type Entrance = { x: number; z: number; side: Side };
export type Species = "oak" | "pine" | "birch";
export type Plant = { x: number; z: number; kind: "tree" | "shrub"; scale: number; species: Species; rot: number };
export type Pilaster = { x: number; z: number; gate: boolean };
export type Flower = { x: number; z: number; tint: number; scale: number };
export type Bed = { rect: Rect; flowers: Flower[] };
export type PropKind = "planter" | "bench" | "table" | "chair" | "lamp";
export type Prop = { x: number; z: number; rot: number; kind: PropKind; r: number }; // r: the circle it blocks (m)
export type Layout = {
  plot: Rect; entrance: Entrance | null; path: Rect | null; walls: Rect[]; plants: Plant[];
  pilasters: Pilaster[]; gate: Rect | null; hedge: { x: number; z: number }[]; beds: Bed[]; props: Prop[];
};

export const SITE = {
  pathWidth: 1.2,
  gateWidth: 1.6,
  wallThickness: 0.25,
  minSetback: 4,
  maxSetback: 7,
  inset: 1.3, // planting centre from the boundary
  clear: 1.1, // planting centre from the footprint
  pathClear: 0.9, // planting centre from the path edge
  pilasterEvery: 3, // m between boundary pilasters
  hedgeInset: 0.7, // hedge centre from the boundary
  hedgeStep: 0.8, // m between hedge bushes
  trunk: 0.2, // trunk collider radius at scale 1
};

export const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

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

/** Small deterministic generator (mulberry32): no Math.random, so the same plot always looks the same. */
export function rngOf(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** A seed from the model's footprint (to the centimetre): the same building plants alike on every load. */
export const seedOf = (foot: Rect) => [foot.x0, foot.z0, foot.x1, foot.z1].reduce((h, v) => Math.imul(h ^ Math.round(v * 100), 16777619) >>> 0, 2166136261);

const SPECIES: Species[] = ["oak", "pine", "birch"];

/** Trees at the corners, shrubs along the front and the sides; none within the footprint or on the path. */
export function plantingOf(plot: Rect, foot: Rect, e: Entrance | null, path: Rect | null, seed = seedOf(foot)): Plant[] {
  const rnd = rngOf(seed);
  const m = SITE.inset;
  const [x0, x1, z0, z1] = [plot.x0 + m, plot.x1 - m, plot.z0 + m, plot.z1 - m];
  const mid = (a: number, b: number, f: number) => a + (b - a) * f;
  const front: Side = e?.side ?? "z1";
  const cand: Pick<Plant, "x" | "z" | "kind">[] = [
    { x: x0, z: z0, kind: "tree" }, { x: x1, z: z0, kind: "tree" }, { x: x0, z: z1, kind: "tree" }, { x: x1, z: z1, kind: "tree" },
    ...[0.2, 0.8].map((f) => (along(front) ? { x: front === "x0" ? x0 : x1, z: mid(z0, z1, f), kind: "shrub" as const } : { x: mid(x0, x1, f), z: front === "z0" ? z0 : z1, kind: "shrub" as const })),
    ...[0.14, 0.86].map((f) => (along(front) ? { x: front === "x0" ? x1 : x0, z: mid(z0, z1, f), kind: "shrub" as const } : { x: mid(x0, x1, f), z: front === "z0" ? z1 : z0, kind: "shrub" as const })), // the back, off the patio
    ...(along(front) ? [{ x: mid(x0, x1, 0.5), z: z0, kind: "shrub" as const }, { x: mid(x0, x1, 0.5), z: z1, kind: "shrub" as const }] : [{ x: x0, z: mid(z0, z1, 0.5), kind: "shrub" as const }, { x: x1, z: mid(z0, z1, 0.5), kind: "shrub" as const }]), // the sides
  ];
  const pathBox = path && { x0: path.x0 - SITE.pathClear, x1: path.x1 + SITE.pathClear, z0: path.z0 - SITE.pathClear, z1: path.z1 + SITE.pathClear };
  const seen = new Set<string>();
  let k = Math.trunc(rnd() * 3); // the first tree's species; the next ones follow round, so all three show on a plot with 3+ trees
  return cand
    .filter((c) => inside(plot, c.x, c.z) && !inside(foot, c.x, c.z, SITE.clear) && !(pathBox && inside(pathBox, c.x, c.z)))
    .filter((c) => !seen.has(`${c.x.toFixed(2)},${c.z.toFixed(2)}`) && seen.add(`${c.x.toFixed(2)},${c.z.toFixed(2)}`))
    .map((c) => ({ ...c, scale: 0.85 + rnd() * 0.3, species: c.kind === "tree" ? SPECIES[k++ % 3] : "oak", rot: rnd() * Math.PI * 2 }));
}

/** Boundary pilasters: at the corners, either side of the gate (the gate posts) and so every `every` m between. */
export function pilastersOf(plot: Rect, e: Entrance | null, every = SITE.pilasterEvery): Pilaster[] {
  const g = SITE.gateWidth / 2, t = SITE.wallThickness;
  const out: Pilaster[] = [];
  const run = (ax: number, az: number, bx: number, bz: number, gate: [boolean, boolean]) => {
    const n = Math.max(1, Math.ceil(Math.hypot(bx - ax, bz - az) / every));
    for (let i = 0; i <= n; i++) out.push({ x: ax + ((bx - ax) * i) / n, z: az + ((bz - az) * i) / n, gate: (i === 0 && gate[0]) || (i === n && gate[1]) });
  };
  const edges: [Side, number, number, number, number][] = [["z0", plot.x0, plot.z0, plot.x1, plot.z0], ["z1", plot.x0, plot.z1, plot.x1, plot.z1], ["x0", plot.x0, plot.z0, plot.x0, plot.z1], ["x1", plot.x1, plot.z0, plot.x1, plot.z1]];
  for (const [side, ax, az, bx, bz] of edges) {
    if (!e || e.side !== side) { run(ax, az, bx, bz, [false, false]); continue; }
    const c = along(side) ? e.z : e.x, h = g + t / 2; // posts stand just outside the gap
    if (along(side)) { run(ax, az, ax, c - h, [false, true]); run(ax, c + h, bx, bz, [true, false]); }
    else { run(ax, az, c - h, az, [false, true]); run(c + h, az, bx, bz, [true, false]); }
  }
  const seen = new Set<string>();
  return out.filter((p) => !seen.has(`${p.x.toFixed(1)},${p.z.toFixed(1)}`) && seen.add(`${p.x.toFixed(1)},${p.z.toFixed(1)}`));
}

/** The closed gate leaf across the gap (it also stops a walker leaving the plot); null without an entrance. */
export function gateOf(plot: Rect, e: Entrance | null): Rect | null {
  if (!e) return null;
  const g = SITE.gateWidth / 2, t = 0.04;
  const at = e.side === "x0" ? plot.x0 : e.side === "x1" ? plot.x1 : e.side === "z0" ? plot.z0 : plot.z1;
  return along(e.side) ? { x0: at - t, x1: at + t, z0: e.z - g, z1: e.z + g } : { x0: e.x - g, x1: e.x + g, z0: at - t, z1: at + t };
}

/** Hedge bush centres just inside the boundary, with gaps at the gate and near the corner trees. */
export function hedgeOf(plot: Rect, e: Entrance | null, plants: Plant[]): { x: number; z: number }[] {
  const h = SITE.hedgeInset, step = SITE.hedgeStep;
  const pts: { x: number; z: number }[] = [];
  const line = (ax: number, az: number, bx: number, bz: number) => {
    const n = Math.max(1, Math.round(Math.hypot(bx - ax, bz - az) / step));
    for (let i = 0; i <= n; i++) pts.push({ x: ax + ((bx - ax) * i) / n, z: az + ((bz - az) * i) / n });
  };
  const [x0, x1, z0, z1] = [plot.x0 + h, plot.x1 - h, plot.z0 + h, plot.z1 - h];
  line(x0, z0, x1, z0); line(x0, z1, x1, z1); line(x0, z0 + step, x0, z1 - step); line(x1, z0 + step, x1, z1 - step);
  const gate = gateOf(plot, e);
  const gc = gate && { x: (gate.x0 + gate.x1) / 2, z: (gate.z0 + gate.z1) / 2 };
  const open = SITE.gateWidth / 2 + 0.9 + h;
  const seen = new Set<string>();
  return pts.filter((p) => {
    if (gc && Math.hypot(p.x - gc.x, p.z - gc.z) < open) return false;
    if (plants.some((q) => q.kind === "tree" && Math.hypot(p.x - q.x, p.z - q.z) < 1.2)) return false;
    const key = `${p.x.toFixed(2)},${p.z.toFixed(2)}`;
    return !seen.has(key) && seen.add(key);
  });
}

/** The house face the entrance is on and the unit vectors out of it and along it; null when the door is not on the bounding face (a notch). */
function frontOf(foot: Rect, e: Entrance | null) {
  if (!e) return null;
  const face = e.side === "x0" ? foot.x0 : e.side === "x1" ? foot.x1 : e.side === "z0" ? foot.z0 : foot.z1;
  if (Math.abs((along(e.side) ? e.x : e.z) - face) > 0.6) return null;
  const s = e.side === "x1" || e.side === "z1" ? 1 : -1;
  const out = along(e.side) ? { x: s, z: 0 } : { x: 0, z: s };
  const lat = { x: Math.abs(out.z), z: Math.abs(out.x) };
  const o = along(e.side) ? { x: face, z: e.z } : { x: e.x, z: face };
  const at = (d: number, l: number) => ({ x: o.x + out.x * d + lat.x * l, z: o.z + out.z * d + lat.z * l });
  return { out, lat, at, rot: Math.atan2(-out.x, -out.z) }; // rot: a prop's front (+z) faces the house
}

/** Flower beds along the house front on both sides of the door, with seeded flowers. */
export function bedsOf(plot: Rect, foot: Rect, e: Entrance | null, path: Rect | null, seed = seedOf(foot)): Bed[] {
  const f = frontOf(foot, e);
  if (!f) return [];
  const rnd = rngOf(seed ^ 0x9e3779b9);
  const beds: Bed[] = [];
  for (const sign of [-1, 1]) {
    const a = f.at(0.12, sign * 1.7), b = f.at(0.9, sign * 4.2);
    const rect: Rect = { x0: Math.min(a.x, b.x), x1: Math.max(a.x, b.x), z0: Math.min(a.z, b.z), z1: Math.max(a.z, b.z) };
    if (rect.x0 < plot.x0 + 1 || rect.x1 > plot.x1 - 1 || rect.z0 < plot.z0 + 1 || rect.z1 > plot.z1 - 1) continue;
    if (rect.x0 < foot.x1 && rect.x1 > foot.x0 && rect.z0 < foot.z1 && rect.z1 > foot.z0) continue;
    if (path && rect.x0 < path.x1 && rect.x1 > path.x0 && rect.z0 < path.z1 && rect.z1 > path.z0) continue;
    const flowers: Flower[] = [];
    for (let i = 0; i < 16; i++) flowers.push({ x: rect.x0 + 0.08 + rnd() * (rect.x1 - rect.x0 - 0.16), z: rect.z0 + 0.08 + rnd() * (rect.z1 - rect.z0 - 0.16), tint: Math.trunc(rnd() * 4), scale: 0.7 + rnd() * 0.6 });
    beds.push({ rect, flowers });
  }
  return beds;
}

/** Planters at the door, lamps along the path, a patio set behind the house and a bench in a side yard. Each is kept
 *  only where its circle is in the plot, off the house, the path, the gate and the planting, and clear of the others. */
export function propsOf(plot: Rect, foot: Rect, e: Entrance | null, path: Rect | null, plants: Plant[], beds: Bed[] = []): Prop[] {
  const placed: Prop[] = [];
  const fits = (x: number, z: number, r: number, hug = false) => {
    if (!inside(plot, x, z, -(SITE.hedgeInset + r))) return false; // inside the hedge line
    const mf = r + (hug ? 0.05 : 0.4);
    if (inside(foot, x, z, mf)) return false;
    if (path && inside({ x0: path.x0 - r - 0.05, x1: path.x1 + r + 0.05, z0: path.z0 - r - 0.05, z1: path.z1 + r + 0.05 }, x, z)) return false;
    if (beds.some((b) => inside({ x0: b.rect.x0 - r, x1: b.rect.x1 + r, z0: b.rect.z0 - r, z1: b.rect.z1 + r }, x, z))) return false;
    if (plants.some((q) => Math.hypot(q.x - x, q.z - z) < r + (q.kind === "tree" ? 0.9 : 0.6) * q.scale)) return false;
    return !placed.some((p) => Math.hypot(p.x - x, p.z - z) < r + p.r + 0.05);
  };
  const add = (kind: PropKind, x: number, z: number, rot: number, r: number, hug = false) => {
    if (!fits(x, z, r, hug)) return false;
    placed.push({ kind, x, z, rot, r });
    return true;
  };
  const f = frontOf(foot, e);
  if (f && path) {
    for (const sign of [-1, 1]) {
      const p = f.at(0.45, sign * 1.05);
      add("planter", p.x, p.z, 0, 0.32, true);
    }
    const len = Math.max(path.x1 - path.x0, path.z1 - path.z0); // the path's long side
    [[0.3, -1], [0.6, 1]].forEach(([d, sign]) => {
      const p = f.at(len * d + 0.4, sign * (SITE.pathWidth / 2 + 0.45));
      add("lamp", p.x, p.z, 0, 0.14);
    });
  }
  // the back and the sides, relative to the entrance side (z1 when there is none)
  const front: Side = e?.side ?? "z1";
  const cx = (foot.x0 + foot.x1) / 2, cz = (foot.z0 + foot.z1) / 2;
  const back = front === "x0" ? { x: foot.x1 + 2, z: cz } : front === "x1" ? { x: foot.x0 - 2, z: cz } : front === "z0" ? { x: cx, z: foot.z1 + 2 } : { x: cx, z: foot.z0 - 2 };
  if (fits(back.x, back.z, 1.15)) {
    add("table", back.x, back.z, 0, 0.6);
    for (let i = 0; i < 4; i++) {
      const a = (i * Math.PI) / 2 + Math.PI / 4;
      placed.push({ kind: "chair", x: back.x + Math.sin(a) * 0.85, z: back.z + Math.cos(a) * 0.85, rot: a + Math.PI, r: 0.25 });
    }
  }
  const sideAt = (f0: number, sign: number) => along(front)
    ? { x: plot.x0 + (plot.x1 - plot.x0) * f0, z: sign < 0 ? plot.z0 + SITE.hedgeInset + 0.9 : plot.z1 - SITE.hedgeInset - 0.9, rot: sign < 0 ? 0 : Math.PI }
    : { x: sign < 0 ? plot.x0 + SITE.hedgeInset + 0.9 : plot.x1 - SITE.hedgeInset - 0.9, z: plot.z0 + (plot.z1 - plot.z0) * f0, rot: sign < 0 ? Math.PI / 2 : -Math.PI / 2 };
  for (const [f0, sign] of [[0.3, 1], [0.7, -1]] as const) {
    const p = sideAt(f0, sign);
    if (add("bench", p.x, p.z, p.rot, 0.8)) break;
  }
  return placed;
}

/** Walk colliders as circles in plan (metres): tree trunks and every prop. */
export const circlesOf = (l: Layout): { x: number; z: number; r: number; h: number }[] => [
  ...l.plants.filter((p) => p.kind === "tree").map((p) => ({ x: p.x, z: p.z, r: SITE.trunk * p.scale, h: 2 })),
  ...l.props.map((p) => ({ x: p.x, z: p.z, r: p.kind === "lamp" ? 0.1 : p.kind === "chair" ? 0.25 : p.r * 0.85, h: p.kind === "lamp" ? 2 : 1 })),
];

/** The whole layout for a footprint (the building's plan bounds) and its exterior doors. */
export function layoutOf(foot: Rect, doors: Door[]): Layout {
  const plot = plotOf(foot);
  const entrance = pickEntrance(doors, plot);
  const path = entrance && pathOf(entrance, plot);
  const seed = seedOf(foot);
  const plants = plantingOf(plot, foot, entrance, path, seed);
  const beds = bedsOf(plot, foot, entrance, path, seed);
  return {
    plot, entrance, path, walls: boundaryOf(plot, entrance), plants,
    pilasters: pilastersOf(plot, entrance), gate: gateOf(plot, entrance), hedge: hedgeOf(plot, entrance, plants), beds,
    props: propsOf(plot, foot, entrance, path, plants, beds),
  };
}
