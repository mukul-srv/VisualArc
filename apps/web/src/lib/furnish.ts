// Rule-based auto-furnish. Pure: canonical floor in, staged pieces out. Nothing here reads or changes a measurement:
// pieces are `defaulted` (a catalogue size) or `inferred` (placed by rule from the room's walls and openings),
// never source geometry. Same input, same output (no randomness). Units: plan mm, rot = direction the front faces.
import { pointInPolygon as inside } from "./plan-edit";

export type Pt = [number, number];
// `as`: what the user chose to stage in a room whose name says nothing (lib/furnish-as.ts); never part of the drawing
export type RoomIn = { id: string; name: string; name_source?: string; polygon: Pt[]; holes?: Pt[][]; as?: RoomType };
export type OpeningIn = { kind: string; span: { start: Pt; end: Pt }; width: { value: number } };
export type StairIn = { polygon: Pt[] };
export type ColumnIn = { polygon?: Pt[] | null; centre?: Pt | null; radius?: { value: number } | null };
// a wall's own height (null: unknown, so it limits nothing); thickness widens "this wall bounds that room" to its own width
export type WallIn = { centreline: { start: Pt; end: Pt }; thickness: { value: number }; height?: { value: number } | null };
export type FloorIn = { rooms: RoomIn[]; openings: OpeningIn[]; stairs?: StairIn[]; ramps?: StairIn[]; columns?: ColumnIn[]; walls?: WallIn[]; ceiling_height?: { value: number } | null; house_style?: string };

export type Kind =
  | "sofa" | "armchair" | "coffee-table" | "tv-unit" | "rug" | "plant" | "floor-lamp"
  | "bed" | "bedside" | "wardrobe"
  | "counter" | "wall-cabinet" | "fridge" | "dining-table" | "chair" | "sideboard"
  | "toilet" | "vanity" | "shower"
  | "desk" | "bookcase" | "console"
  | "art" | "curtain" | "pendant" | "runner" | "stool" | "island" | "bench" | "side-table"
  | "shelving" | "boxes";
export type RoomType = "living" | "bedroom" | "kitchen" | "dining" | "bath" | "study" | "hall" | "store";
export type Piece = {
  id: string; room: string; kind: Kind; x: number; y: number; rot: number; w: number; d: number; h: number;
  source: "inferred" | "defaulted" | "user_provided"; // inferred: position by rule from this room's walls; defaulted: catalogue size; user_provided: edited or added by a person (lib/furniture-edits.ts)
  model?: string; // the catalogue file the user picked for this piece (public/furniture); absent = the viewer's own choice
};
export type Result = {
  pieces: Piece[];
  skipped: { room: string; name: string; why: string }[];
  chosen: { room: string; name: string; type: RoomType; fitted: boolean }[]; // furnished by the user's choice
  limited: number; // pieces lowered or left out because the room's walls are lower than the piece
};

// Words in the room's own label, never a guess: an unrecognised name stays empty and is reported.
const TYPES: [RoomType, RegExp][] = [
  ["bath", /\b(bath|toilet|wc|w\.c|shower|powder|lavatory)/i],
  ["kitchen", /kitchen|pantry/i],
  ["bedroom", /bed ?room|\bbed\b|master|maid|guest room|nursery/i],
  ["living", /living|lounge|majlis|sitting|family room|drawing/i],
  ["dining", /dining/i],
  ["study", /study|office|library|work ?room/i],
  ["hall", /\bhall|entry|entrance|foyer|lobby|corridor|passage/i],
];
export function roomType(name: string): RoomType | null {
  const n = name.split("\n")[0];
  return TYPES.find(([, re]) => re.test(n))?.[0] ?? null;
}
/** The groups to furnish: a combined label ("Living / Dining") gets both; otherwise the first type that matches. */
export function roomTypes(name: string): RoomType[] {
  const t = roomType(name);
  return t === "living" && /dining/i.test(name.split("\n")[0]) ? ["living", "dining"] : t ? [t] : [];
}
/** The room's own label decides; the user's choice counts only where the label says nothing. */
export function typesOf(room: RoomIn): RoomType[] {
  const named = roomTypes(room.name);
  return named.length || !room.as ? named : [room.as];
}

// ---- geometry
const area = (p: Pt[]) => p.reduce((s, a, i) => s + (a[0] * p[(i + 1) % p.length][1] - p[(i + 1) % p.length][0] * a[1]), 0) / 2;
export { inside };
const cross = (a: Pt, b: Pt, c: Pt, d: Pt) => {
  const o = (p: Pt, q: Pt, r: Pt) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
  return o(a, b, c) * o(a, b, d) < 0 && o(c, d, a) * o(c, d, b) < 0;
};
/** True when a box edge properly crosses an edge of the ring (touching along a wall is allowed). */
const edgesCross = (c: Pt[], ring: Pt[]) =>
  c.some((p, i) => ring.some((q, j) => cross(p, c[(i + 1) % c.length], q, ring[(j + 1) % ring.length])));
/** Drop duplicate and straight-through vertices: a wall split at junctions is still one wall. */
export function simplify(poly: Pt[]): Pt[] {
  const out = [...poly];
  for (let i = 0; i < out.length && out.length > 3; ) {
    const a = out[(i + out.length - 1) % out.length], b = out[(i + 1) % out.length];
    if (dist(a, out[i]) < 1 || distToSeg(out[i], a, b) < 1) {
      out.splice(i, 1);
      i = 0;
    } else i++;
  }
  return out;
}
type Box = { x: number; y: number; rot: number; w: number; d: number };
export const corners = (b: Box, grow = 0): Pt[] => {
  const c = Math.cos(b.rot), s = Math.sin(b.rot), hw = b.w / 2 + grow, hd = b.d / 2 + grow;
  return ([[-hw, -hd], [hw, -hd], [hw, hd], [-hw, hd]] as Pt[]).map(([u, v]) => [b.x - s * u + c * v, b.y + c * u + s * v]);
};
export function overlap(a: Pt[], b: Pt[]): boolean {
  for (const poly of [a, b]) {
    for (let i = 0; i < poly.length; i++) {
      const [x1, y1] = poly[i], [x2, y2] = poly[(i + 1) % poly.length];
      const nx = y1 - y2, ny = x2 - x1;
      const proj = (q: Pt[]) => q.map(([x, y]) => x * nx + y * ny);
      const pa = proj(a), pb = proj(b);
      if (Math.max(...pa) <= Math.min(...pb) + 1e-6 || Math.max(...pb) <= Math.min(...pa) + 1e-6) return false;
    }
  }
  return true;
}

export const SIZES: Record<Kind, [number, number, number]> = {
  sofa: [2100, 900, 800], armchair: [800, 800, 850], "coffee-table": [1100, 600, 400], "tv-unit": [1600, 400, 500],
  rug: [2400, 1700, 10], plant: [400, 400, 1200], "floor-lamp": [300, 300, 1600],
  bed: [1600, 2100, 550], bedside: [450, 400, 500], wardrobe: [1800, 600, 2100],
  counter: [3000, 600, 900], "wall-cabinet": [3000, 330, 700], fridge: [700, 700, 1800],
  "dining-table": [1600, 900, 750], chair: [450, 450, 850], sideboard: [1400, 450, 850],
  toilet: [400, 700, 800], vanity: [700, 450, 850], shower: [900, 900, 10],
  desk: [1400, 700, 750], bookcase: [900, 350, 2000], console: [1000, 350, 850],
  art: [1000, 30, 700], curtain: [300, 100, 2300], pendant: [450, 450, 2700], runner: [3000, 800, 10], // pendant h: the ceiling it hangs from
  stool: [360, 360, 650], island: [1600, 700, 900], bench: [1200, 400, 450], "side-table": [450, 450, 550],
  shelving: [1200, 450, 1900], boxes: [600, 450, 750],
};
const SOFT: Kind[] = ["rug", "shower", "runner", "art", "pendant"]; // lie flat or hang: others may stand there

type Ctx = { room: RoomIn; poly: Pt[]; blocks: Pt[][]; zones: { box: Pt[]; tall: boolean }[]; placed: (Box & { kind: Kind; grow: number; h: number })[]; walk: Walk | null; out: Piece[]; n: number; ceil: number; fans: boolean; limited: number };

// ---- walkway: a flood fill from the doors over the cells a person's centre can occupy (600 mm clear)
const CELL = 100, CLEAR = 300;
const MAX_CELLS = 1_000_000; // a drawing-sized room is far below this; a hostile huge polygon must not allocate a giant grid
const PASSABLE: Kind[] = ["rug", "shower", "chair", "wall-cabinet", "runner", "stool", "art", "pendant"]; // lie flat, hang or are pushed aside
const FRONTED: Kind[] = ["wardrobe", "fridge", "counter", "toilet", "vanity", "bookcase", "shelving"]; // useless if unreachable
type Walk = { x0: number; y0: number; nx: number; ny: number; free: Uint8Array; doors: number[]; link: Int32Array; fronts: number[][] };

function eachCell(w: Pick<Walk, "x0" | "y0" | "nx" | "ny">, around: Pt[], fn: (i: number, p: Pt) => void) {
  const xs = around.map((p) => p[0]), ys = around.map((p) => p[1]);
  const lo = (v: number, o: number) => Math.max(0, Math.ceil((v - o) / CELL)), hi = (v: number, o: number, n: number) => Math.min(n - 1, Math.floor((v - o) / CELL));
  for (let j = lo(Math.min(...ys), w.y0); j <= hi(Math.max(...ys), w.y0, w.ny); j++)
    for (let i = lo(Math.min(...xs), w.x0); i <= hi(Math.max(...xs), w.x0, w.nx); i++) fn(j * w.nx + i, [w.x0 + i * CELL, w.y0 + j * CELL]);
}
/** Component number of every free cell reachable from a door (0: none). The outermost cells are never free. */
function flood(free: Uint8Array, nx: number, doors: number[]): Int32Array {
  const label = new Int32Array(free.length);
  doors.forEach((door, k) => {
    if (!free[door] || label[door]) return;
    const todo = [door];
    label[door] = k + 1;
    while (todo.length) {
      const i = todo.pop()!;
      for (const j of [i - 1, i + 1, i - nx, i + nx]) if (free[j] && !label[j]) { label[j] = k + 1; todo.push(j); }
    }
  });
  return label;
}
const nearRing = (p: Pt, ring: Pt[]) => ring.some((a, i) => distToSeg(p, a, ring[(i + 1) % ring.length]) < CLEAR - 1);
/** The room edge an opening sits in (parallel, within 400 mm): its start, direction, length and the opening's middle along it. */
function wallAt(poly: Pt[], o: OpeningIn) {
  const { start: s, end: e } = o.span;
  const mid: Pt = [(s[0] + e[0]) / 2, (s[1] + e[1]) / 2];
  let pick: { a: Pt; ex: number; ey: number; len: number; t: number } | null = null, near = 400;
  poly.forEach((a, i) => {
    const b = poly[(i + 1) % poly.length];
    const len = dist(a, b), ex = (b[0] - a[0]) / len, ey = (b[1] - a[1]) / len;
    const off = distToSeg(mid, a, b);
    if (off > near || Math.abs(ex * (e[1] - s[1]) - ey * (e[0] - s[0])) > 0.1 * dist(s, e)) return;
    pick = { a, ex, ey, len, t: (mid[0] - a[0]) * ex + (mid[1] - a[1]) * ey };
    near = off;
  });
  return pick as { a: Pt; ex: number; ey: number; len: number; t: number } | null;
}
/** The empty room's walkway, or null when no door opens onto one (then nothing is checked). */
function startWalk(poly: Pt[], rings: Pt[][], doors: OpeningIn[]): Walk | null {
  const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]);
  const x0 = Math.min(...xs), y0 = Math.min(...ys);
  const grid = { x0, y0, nx: Math.floor((Math.max(...xs) - x0) / CELL) + 1, ny: Math.floor((Math.max(...ys) - y0) / CELL) + 1 };
  if (!(grid.nx * grid.ny <= MAX_CELLS)) return null; // also rejects NaN; then nothing is checked
  // just inside each door of this room
  const entries = doors.flatMap((o) => {
    const w = wallAt(poly, o);
    return w ? [[w.a[0] + w.ex * w.t - w.ey * (CLEAR + 50), w.a[1] + w.ey * w.t + w.ex * (CLEAR + 50)] as Pt] : [];
  });
  if (!entries.length) return null;
  const free = new Uint8Array(grid.nx * grid.ny);
  eachCell(grid, poly, (i, p) => {
    if (inside(p, poly) && !rings.some((r) => inside(p, r)) && ![poly, ...rings].some((r) => nearRing(p, r))) free[i] = 1;
  });
  const cells = entries.flatMap((at) => {
    let cell = -1, near = CLEAR;
    eachCell(grid, corners({ x: at[0], y: at[1], rot: 0, w: 2 * CLEAR, d: 2 * CLEAR }), (i, p) => {
      if (free[i] && dist(p, at) <= near) { cell = i; near = dist(p, at); }
    });
    return cell < 0 ? [] : [cell];
  });
  return cells.length ? { ...grid, free, doors: cells, link: flood(free, grid.nx, cells), fronts: [] } : null;
}
/** The walkway with this piece standing in it, or null when it cuts a door off or leaves a front out of reach. */
function walkWith(w: Walk, b: Box, kind: Kind): Walk | null {
  const free = w.free.slice(), front: number[] = [];
  const c = Math.cos(b.rot), s = Math.sin(b.rot);
  eachCell(w, corners(b, CLEAR + 2 * CELL), (i, [x, y]) => {
    const ahead = (x - b.x) * c + (y - b.y) * s, side = Math.abs((y - b.y) * c - (x - b.x) * s);
    if (Math.hypot(Math.max(side - b.w / 2, 0), Math.max(Math.abs(ahead) - b.d / 2, 0)) < CLEAR - 5) free[i] = 0; // 5: wall pieces stand 5 mm off
    else if (side <= b.w / 2 && ahead > 0 && ahead <= b.d / 2 + CLEAR + 2 * CELL) front.push(i);
  });
  const fronts = FRONTED.includes(kind) ? [...w.fronts, front] : w.fronts;
  const link = flood(free, w.nx, w.doors);
  const was = w.doors.map((d) => w.link[d]), now = w.doors.map((d) => link[d]);
  if (was.some((a, i) => a && was.some((o, j) => o === a && (!now[i] || now[i] !== now[j])))) return null;
  return fronts.every((f) => f.some((i) => link[i])) ? { ...w, free, link, fronts } : null;
}

function fits(ctx: Ctx, b: Box, kind: Kind, h: number, grow: number): boolean {
  const c = corners(b);
  if (!c.every((p) => inside(p, ctx.poly))) return false;
  if (edgesCross(c, ctx.poly)) return false; // an L-shaped room's re-entrant corner cuts between the corners
  if (ctx.room.holes?.some((hole) => c.some((p) => inside(p, hole)) || edgesCross(c, hole) || hole.some((p) => inside(p, c)))) return false;
  if (ctx.blocks.some((k) => overlap(c, k))) return false; // stairs, ramps, columns: nothing, not even a rug
  const big = corners(b, grow);
  const reach = kind === "art" ? 2000 : h; // art hangs high: it must stay off windows
  // a runner lies flat past the doors of a corridor; the opening itself is in the wall, outside the room
  if (kind !== "runner" && ctx.zones.some((z) => (z.tall ? reach > 900 : true) && overlap(big, z.box))) return false;
  const clearOf = (kinds: Kind[]) => !ctx.placed.some((o) => kinds.includes(o.kind) && overlap(c, corners(o)));
  if (kind === "rug" || kind === "runner") return clearOf(["rug", "runner", "shower"]); // two flat things would z-fight
  // art hangs over low furniture, never into a wardrobe, a fridge or an upper cabinet
  if (kind === "art") return clearOf(["art", "curtain", "wall-cabinet"]) && !ctx.placed.some((o) => o.h > 1200 && overlap(c, corners(o)));
  if (kind === "wall-cabinet" || kind === "pendant") return true; // they hang above what shares their footprint
  return !ctx.placed.some((o) => !SOFT.includes(o.kind) && overlap(corners(b, grow), corners(o, 0)));
}
const HANG: Partial<Record<Kind, number>> = { "wall-cabinet": 1400 }; // height of the underside of what hangs on the wall (furniture.ts builds it there)
const MIN_HUNG = 300; // a wall cabinet shorter than this is not worth hanging
const UNCAPPED: Kind[] = ["pendant", "art", "curtain"]; // these already follow the room height
/** Height the piece can have under the room's top, or null when it cannot hang or stand there at all. */
function limit(ctx: Ctx, kind: Kind, h: number): number | null {
  if (UNCAPPED.includes(kind) || SOFT.includes(kind)) return h;
  const room = ctx.ceil - (HANG[kind] ?? 0);
  if (h <= room) return h;
  return room >= (HANG[kind] ? MIN_HUNG : 0) && room > 0 ? room : null;
}
/** Place the piece, unless it would break the walkway. */
function put(ctx: Ctx, kind: Kind, b: Box, grow: number, size?: [number, number, number], defaulted = false): Piece | null {
  const [w, d, full] = size ?? SIZES[kind];
  const h = limit(ctx, kind, full);
  if (h === null) {
    ctx.limited++; // dropped for height: its callers try no other spot for it
    return null;
  }
  if (ctx.walk && !PASSABLE.includes(kind)) {
    const next = walkWith(ctx.walk, b, kind);
    if (!next) return null;
    ctx.walk = next;
  }
  if (h < full) ctx.limited++; // counted once the piece is really placed
  const p: Piece = { id: `${ctx.room.id}-${kind}-${ctx.n++}`, room: ctx.room.id, kind, x: Math.round(b.x), y: Math.round(b.y), rot: b.rot, w, d, h, source: defaulted ? "defaulted" : "inferred" };
  ctx.placed.push({ ...b, kind, grow, h });
  ctx.out.push(p);
  return p;
}

type Cand = Box & { score: number; edge: number; t: number; len: number };
/** Positions with the back against a wall, facing into the room. */
function wallCands(ctx: Ctx, w: number, d: number, kind: Kind, h: number, grow: number): Cand[] {
  const out: Cand[] = [];
  const poly = ctx.poly;
  poly.forEach((p, i) => {
    const q = poly[(i + 1) % poly.length];
    const len = Math.hypot(q[0] - p[0], q[1] - p[1]);
    if (len < w + 200) return;
    const ex = (q[0] - p[0]) / len, ey = (q[1] - p[1]) / len;
    const nx = -ey, ny = ex; // interior side (polygon is counter-clockwise)
    const rot = Math.atan2(ny, nx);
    const ts = new Set<number>([len / 2]);
    for (let t = w / 2 + 80; t <= len - w / 2 - 80; t += 150) ts.add(t);
    for (const t of ts) {
      const b = { x: p[0] + ex * t + nx * (d / 2 + 5), y: p[1] + ey * t + ny * (d / 2 + 5), rot, w, d };
      if (fits(ctx, b, kind, h, grow)) out.push({ ...b, score: 0, edge: i, t, len });
    }
  });
  return out;
}
export const dist = (a: Pt, b: Pt) => Math.hypot(a[0] - b[0], a[1] - b[1]);

function nearOpening(ctx: Ctx, x: number, y: number): number {
  return Math.min(...ctx.zones.map((z) => dist([x, y], [(z.box[0][0] + z.box[2][0]) / 2, (z.box[0][1] + z.box[2][1]) / 2])), 1e6);
}

/** The best-scoring candidate that keeps the walkway (tested lazily, best first; ties keep their order). */
function putBest(ctx: Ctx, kind: Kind, cands: (Box & { score: number })[], grow: number, size?: [number, number, number]): Piece | null {
  for (const c of cands.sort((a, b) => (Math.abs(a.score - b.score) <= 1e-9 ? 0 : b.score - a.score))) {
    const p = put(ctx, kind, c, grow, size);
    if (p) return p;
  }
  return null;
}

/** Place against a wall: scores pick the wall; ties go to the centre of the longest, door-free wall. */
function onWall(ctx: Ctx, kind: Kind, size?: [number, number, number], grow = 150, extra?: (c: Cand) => number): Piece | null {
  const [w, d, h] = size ?? SIZES[kind];
  for (const g of [grow, grow / 2, 0]) { // a tight room gets less elbow room rather than no piece
    const cs = wallCands(ctx, w, d, kind, h, g);
    cs.forEach((c) => {
      c.score = c.len / 1000 + Math.min(nearOpening(ctx, c.x, c.y), 3000) / 1500 - Math.abs(c.t - c.len / 2) / 4000 + (extra ? extra(c) : 0);
    });
    const p = putBest(ctx, kind, cs, g, size);
    if (p) return p;
  }
  return null;
}
const front = (rot: number): Pt => [Math.cos(rot), Math.sin(rot)];
/** At a point in the frame of an anchor piece: `ahead` along its front, `side` along its width axis. */
function rel(a: Piece, ahead: number, side: number, rot: number, w?: number, d?: number): Box {
  const [fx, fy] = front(a.rot);
  return { x: a.x + fx * ahead + -fy * side, y: a.y + fy * ahead + fx * side, rot, w: w ?? 0, d: d ?? 0 };
}
function tryRel(ctx: Ctx, kind: Kind, a: Piece, ahead: number, side: number, rot: number, grow = 80, size?: [number, number, number]): Piece | null {
  const [w, d, h] = size ?? SIZES[kind];
  const b = { ...rel(a, ahead, side, rot), w, d };
  return fits(ctx, b, kind, h, grow) ? put(ctx, kind, b, grow, size) : null;
}
/** In a corner, axis-aligned to the wall it stands at the end of and facing into the room. */
function corner(ctx: Ctx, kind: Kind, grow = 60): Piece | null {
  const [w, d, h] = SIZES[kind];
  const poly = ctx.poly;
  const cands: (Box & { score: number })[] = [];
  poly.forEach((p, i) => {
    const q = poly[(i + 1) % poly.length];
    const len = dist(p, q);
    if (len < w + 100) return;
    const ex = (q[0] - p[0]) / len, ey = (q[1] - p[1]) / len, nx = -ey, ny = ex;
    for (const t of [w / 2 + 20, len - w / 2 - 20]) {
      const bx = { x: p[0] + ex * t + nx * (d / 2 + 20), y: p[1] + ey * t + ny * (d / 2 + 20), rot: Math.atan2(ny, nx), w, d };
      if (!fits(ctx, bx, kind, h, grow)) continue;
      cands.push({ ...bx, score: nearOpening(ctx, bx.x, bx.y) });
    }
  });
  return putBest(ctx, kind, cands, grow);
}
/** Centred in the room's widest rectangle, aligned to its longest wall. */
function centre(ctx: Ctx, kind: Kind, size?: [number, number, number], grow = 100): Piece | null {
  const [w, d, h] = size ?? SIZES[kind];
  const poly = ctx.poly;
  let cx = 0, cy = 0, a = 0;
  poly.forEach((p, i) => {
    const q = poly[(i + 1) % poly.length];
    const f = p[0] * q[1] - q[0] * p[1];
    a += f; cx += (p[0] + q[0]) * f; cy += (p[1] + q[1]) * f;
  });
  cx /= 3 * a; cy /= 3 * a;
  let ang = 0, L = 0;
  poly.forEach((p, i) => {
    const q = poly[(i + 1) % poly.length];
    const l = dist(p, q);
    if (l > L) { L = l; ang = Math.atan2(q[1] - p[1], q[0] - p[0]); }
  });
  const rot = ang + Math.PI / 2;
  // nearest free spot to the centroid on a 300 mm grid over the room's bounds (a shared room's far end when the near part is taken)
  const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]);
  const cands: (Box & { score: number })[] = [];
  for (let x = Math.min(...xs); x <= Math.max(...xs); x += 300)
    for (let y = Math.min(...ys); y <= Math.max(...ys); y += 300) cands.push({ x, y, rot, w, d, score: -dist([x, y], [cx, cy]) });
  return putBest(ctx, kind, cands.filter((b) => fits(ctx, b, kind, h, grow)), grow, size);
}

/** Footprints nothing may overlap. `overlap` is exact for convex ones; an L-shaped column can only keep out more than itself. */
export function keepOuts(floor: FloorIn): Pt[][] {
  const columns = (floor.columns ?? []).flatMap((c) => {
    if (c.polygon) return [c.polygon];
    // shortcut: a round column keeps out its bounding square, use a finer outline if that loses a piece
    return c.centre && c.radius ? [corners({ x: c.centre[0], y: c.centre[1], rot: 0, w: 2 * c.radius.value, d: 2 * c.radius.value })] : [];
  });
  return [...(floor.stairs ?? []), ...(floor.ramps ?? [])].map((s) => s.polygon).concat(columns);
}

/** Stairs of the floor below in this floor's plan coordinates: each floor is shown at its own offset (mm). */
export const arriving = (stairs: StairIn[], from: { x: number; y: number }, to: { x: number; y: number }): StairIn[] =>
  stairs.map((s) => ({ polygon: s.polygon.map(([x, y]): Pt => [x + from.x - to.x, y + from.y - to.y]) }));

// ---- templates
function living(ctx: Ctx) {
  const sofa = onWall(ctx, "sofa", undefined, 250);
  if (!sofa) return;
  const [fx, fy] = front(sofa.rot);
  // the TV wall faces the sofa: its inward normal points back along the sofa's front
  onWall(ctx, "tv-unit", undefined, 150, (c) => (-(Math.cos(c.rot) * fx + Math.sin(c.rot) * fy) > 0.9 ? 6 : 0) + (dist([c.x, c.y], [sofa.x, sofa.y]) > 2200 ? 2 : -6));
  const table = tryRel(ctx, "coffee-table", sofa, 450 + SIZES["coffee-table"][1] / 2 + SIZES.sofa[1] / 2, 0, sofa.rot + Math.PI, 60);
  const big = area(ctx.poly) > 20e6; // a large room gets both armchairs, a bigger rug and more along the walls
  if (table) (big ? [[3200, 2400], [2400, 1700]] : [[2400, 1700]]).some(([w, d]) => tryRel(ctx, "rug", sofa, 450 + 900, 0, sofa.rot + Math.PI, 0, [w, d, 10]));
  for (const side of [1, -1]) {
    if (tryRel(ctx, "armchair", sofa, 1500, side * 1500, sofa.rot + Math.PI + side * 0.6, 100) && !big) break;
  }
  corner(ctx, "plant");
  corner(ctx, "floor-lamp");
  if (big) {
    onWall(ctx, "sideboard", undefined, 300);
    corner(ctx, "armchair");
    corner(ctx, "plant");
  }
}
function dining(ctx: Ctx) {
  const t = centre(ctx, "dining-table", undefined, 600);
  if (!t) return;
  const n = ctx.poly && area(ctx.poly) > 14e6 ? 3 : 2;
  for (let i = 0; i < n; i++) {
    const off = (i - (n - 1) / 2) * 560;
    tryRel(ctx, "chair", t, t.d / 2 + 255, off, t.rot + Math.PI, 20);
    tryRel(ctx, "chair", t, -t.d / 2 - 255, off, t.rot, 20);
  }
  onWall(ctx, "sideboard");
}
function bedroom(ctx: Ctx) {
  const small = area(ctx.poly) < 9e6;
  const size: [number, number, number] = small ? [1400, 2000, 550] : [1600, 2100, 550];
  const bed = onWall(ctx, "bed", size, 450, (c) => (c.len > size[0] + 1300 ? 4 : 0));
  if (bed) {
    for (const side of [1, -1]) {
      const [bw, bd] = SIZES.bedside;
      tryRel(ctx, "bedside", bed, -bed.d / 2 + bd / 2, side * (bed.w / 2 + bw / 2 + 40), bed.rot, 40);
    }
    tryRel(ctx, "rug", bed, bed.d * 0.15, 0, bed.rot, 0, [bed.w + 800, 1600, 10]);
  }
  [1800, 1200, 900].some((w) => onWall(ctx, "wardrobe", [w, 600, 2100], 600)); // narrower before none
  if (!small) onWall(ctx, "sideboard", undefined, 400); // a dresser
  if (area(ctx.poly) > 16e6) corner(ctx, "armchair");
  corner(ctx, "plant");
}
function kitchen(ctx: Ctx) {
  // a run of base cabinets on the longest door-free wall, as long as fits
  for (const w of [3600, 3000, 2400, 1800, 1200]) {
    const size: [number, number, number] = [w, 600, 900];
    const c = onWall(ctx, "counter", size, 0);
    if (!c) continue;
    const [fx, fy] = front(c.rot);
    const ub = { x: c.x - fx * (300 - 165), y: c.y - fy * (300 - 165), rot: c.rot, w, d: 330 };
    // hangs at 1.4 m+: a window above the run blocks it (the counter below stays)
    if (fits(ctx, ub, "wall-cabinet", 2100, 0)) put(ctx, "wall-cabinet", ub, 0, [w, 330, 700]);
    // beside the run if there is room, else on the wall nearest to it
    if (![1, -1].some((s) => tryRel(ctx, "fridge", c, 50, s * (w / 2 + 400), c.rot, 20))) onWall(ctx, "fridge", undefined, 20, (k) => -dist([k.x, k.y], [c.x, c.y]) / 500);
    break;
  }
  if (area(ctx.poly) > 18e6) {
    const isle = centre(ctx, "island", undefined, 700);
    if (isle) for (const off of [-500, 0, 500]) tryRel(ctx, "stool", isle, isle.d / 2 + 230, off, isle.rot + Math.PI, 20);
  } else if (area(ctx.poly) > 13e6) {
    const t = centre(ctx, "dining-table", [1400, 800, 750], 700);
    if (t) for (const s of [-1, 1]) {
      tryRel(ctx, "chair", t, t.d / 2 + 255, s * 350, t.rot + Math.PI, 20);
      tryRel(ctx, "chair", t, -t.d / 2 - 255, s * 350, t.rot, 20);
    }
  }
}
function bath(ctx: Ctx) {
  onWall(ctx, "toilet", undefined, 350);
  onWall(ctx, "vanity", undefined, 300);
  corner(ctx, "shower", 0);
}
function study(ctx: Ctx) {
  const desk = onWall(ctx, "desk", undefined, 500);
  if (desk) tryRel(ctx, "chair", desk, desk.d / 2 + 275, 0, desk.rot + Math.PI, 20);
  onWall(ctx, "bookcase");
  corner(ctx, "plant");
}
function hall(ctx: Ctx) {
  onWall(ctx, "console", undefined, 600);
  corner(ctx, "plant");
}

function store(ctx: Ctx) {
  corner(ctx, "boxes"); // first: shelving would take every corner of a small room
  for (let i = 0; i < 4; i++) if (![1800, 1200, 900].some((w) => onWall(ctx, "shelving", [w, 450, 1900], 0))) break;
  corner(ctx, "boxes");
}

/** Homes of these house styles (engine `Settings.house_styles`) cool living rooms and bedrooms with a ceiling fan: FAN_DROP is
 *  how far the blades hang down, FAN_CLEAR the head room they need under them. The fan itself is drawn by lib/ceiling.ts. */
export const FAN_DROP = 300, FAN_CLEAR = 2300; // mm
export const hasFans = (houseStyle: string | undefined, ceil: number) => (houseStyle === "indian" || houseStyle === "kerala") && ceil - FAN_DROP >= FAN_CLEAR;

// ---- decor: a second pass over the same room, so it only takes what the furniture above left free
const placedAs = (ctx: Ctx, kind: Kind) => ctx.out.find((p) => p.room === ctx.room.id && p.kind === kind);
/** Art on the wall behind a low piece that stands against it. */
function artOver(ctx: Ctx, a: Piece | undefined) {
  if (!a) return;
  [1200, 800, 500].filter((w) => w <= a.w).some((w) => tryRel(ctx, "art", a, -a.d / 2 + 15, 0, a.rot, 0, [w, 30, 700]));
}
function pendantOver(ctx: Ctx, a: Piece | undefined, ahead = 0) {
  if (a) tryRel(ctx, "pendant", a, ahead, 0, a.rot, 0, [450, 450, ctx.ceil]);
}
/** A panel beside each side of every window of the room (never across the glass). */
function curtains(ctx: Ctx, windows: OpeningIn[]) {
  const h = Math.min(ctx.ceil - 150, 2300);
  for (const o of windows) {
    const w = wallAt(ctx.poly, o);
    if (!w) continue;
    for (const side of [-1, 1]) {
      const t = w.t + side * (o.width.value / 2 + 150);
      if (t < 150 || t > w.len - 150) continue;
      const b = { x: w.a[0] + w.ex * t - w.ey * 55, y: w.a[1] + w.ey * t + w.ex * 55, rot: Math.atan2(w.ex, -w.ey), w: 300, d: 100 };
      if (fits(ctx, b, "curtain", h, 0)) put(ctx, "curtain", b, 0, [300, 100, h]);
    }
  }
}
const DECOR: Record<RoomType, (c: Ctx) => void> = {
  living(ctx) {
    const sofa = placedAs(ctx, "sofa");
    if (sofa) for (const s of [-1, 1]) tryRel(ctx, "side-table", sofa, -sofa.d / 2 + 225, s * (sofa.w / 2 + 265), sofa.rot, 20);
    if (area(ctx.poly) > 28e6) { // a second seating group: a table with an armchair either side
      const t = centre(ctx, "coffee-table", [900, 900, 400], 900);
      if (t) {
        for (const s of [-1, 1]) tryRel(ctx, "armchair", t, s * (t.d / 2 + 650), 0, t.rot + (s > 0 ? Math.PI : 0), 20);
        tryRel(ctx, "rug", t, 0, 0, t.rot, 0, [2200, 2200, 10]);
      }
    }
    if (area(ctx.poly) > 20e6) {
      onWall(ctx, "bookcase");
      onWall(ctx, "console", undefined, 300);
      corner(ctx, "plant");
    }
    artOver(ctx, sofa);
    artOver(ctx, placedAs(ctx, "sideboard"));
    if (!ctx.fans) pendantOver(ctx, placedAs(ctx, "coffee-table"));
  },
  dining(ctx) {
    const t = placedAs(ctx, "dining-table");
    if (t) tryRel(ctx, "rug", t, 0, 0, t.rot, 0, [t.w + 800, t.d + 900, 10]);
    pendantOver(ctx, t);
    artOver(ctx, placedAs(ctx, "sideboard"));
    onWall(ctx, "art");
    corner(ctx, "plant");
  },
  bedroom(ctx) {
    const bed = placedAs(ctx, "bed");
    if (bed) tryRel(ctx, "bench", bed, bed.d / 2 + 250, 0, bed.rot, 20, [Math.min(1200, bed.w - 300), 400, 450]);
    if (area(ctx.poly) > 14e6) {
      const desk = onWall(ctx, "desk", [1200, 600, 750], 400);
      if (desk) tryRel(ctx, "chair", desk, desk.d / 2 + 275, 0, desk.rot + Math.PI, 20);
    }
    artOver(ctx, bed);
    artOver(ctx, placedAs(ctx, "sideboard"));
    if (!ctx.fans) pendantOver(ctx, bed, bed ? bed.d * 0.2 : 0);
  },
  kitchen(ctx) {
    const run = placedAs(ctx, "counter");
    if (run) tryRel(ctx, "runner", run, run.d / 2 + 450, 0, run.rot, 0, [Math.min(run.w, 3000), 700, 10]);
    pendantOver(ctx, placedAs(ctx, "island") ?? placedAs(ctx, "dining-table"));
    corner(ctx, "plant");
    onWall(ctx, "art", [600, 30, 700]);
  },
  hall(ctx) {
    [8000, 6000, 4500, 3000, 2000].some((len) => centre(ctx, "runner", [len, 800, 10], 0));
    artOver(ctx, placedAs(ctx, "console"));
    onWall(ctx, "bench", undefined, 400);
    onWall(ctx, "art");
  },
  study(ctx) {
    const desk = placedAs(ctx, "desk");
    if (desk) tryRel(ctx, "rug", desk, desk.d / 2 + 300, 0, desk.rot, 0, [1600, 1200, 10]);
    if (area(ctx.poly) > 9e6) corner(ctx, "armchair");
    corner(ctx, "floor-lamp");
    onWall(ctx, "art");
  },
  bath(ctx) {
    const v = placedAs(ctx, "vanity");
    if (v) tryRel(ctx, "rug", v, v.d / 2 + 280, 0, v.rot, 0, [700, 450, 10]);
    if (area(ctx.poly) > 7e6) corner(ctx, "plant");
  },
  store() {}, // a store room stays plain
};

/** The room's usable height: the ceiling, or the lowest known wall around the room when that is lower (a user-given wall height is kept, so the furniture follows it). */
export function roomHeight(floor: Pick<FloorIn, "walls" | "ceiling_height">, poly: Pt[]): number {
  const edges = poly.map((p, i) => [p, poly[(i + 1) % poly.length]] as [Pt, Pt]);
  const bounds = ({ centreline: { start: a, end: b }, thickness }: WallIn) => {
    const n = Math.max(1, Math.ceil(dist(a, b) / CELL)); // sampled along the centreline: one end may lie in another room
    return Array.from({ length: n + 1 }, (_, i) => [a[0] + ((b[0] - a[0]) * i) / n, a[1] + ((b[1] - a[1]) * i) / n] as Pt)
      .some((q) => edges.some(([e, f]) => distToSeg(q, e, f) <= thickness.value));
  };
  const heights = (floor.walls ?? []).filter((w) => w.height && w.height.value > 0 && bounds(w)).map((w) => w.height!.value);
  return Math.min(floor.ceiling_height?.value ?? 2700, ...heights);
}

/** Furnish every room whose own label names a known type, or that the user chose one for. The others stay empty and are listed in `skipped`. */
export function furnish(floor: FloorIn): Result {
  let limited = 0;
  const pieces: Piece[] = [];
  const skipped: Result["skipped"] = [];
  const chosen: Result["chosen"] = [];
  const blocks = keepOuts(floor);
  for (const room of floor.rooms) {
    const types = typesOf(room);
    const before = pieces.length;
    if (!types.length) {
      skipped.push({ room: room.id, name: room.name.split("\n")[0], why: room.name_source === "defaulted" ? "no label in the drawing" : "unrecognised room name" });
      continue;
    }
    const outline = simplify(room.polygon);
    const poly = area(outline) >= 0 ? outline : outline.reverse();
    const zones = floor.openings.flatMap((o) => {
      const [sx, sy] = o.span.start, [ex, ey] = o.span.end;
      const mid: Pt = [(sx + ex) / 2, (sy + ey) / 2];
      if (!inside(mid, poly) && poly.every((p, i) => distToSeg(mid, p, poly[(i + 1) % poly.length]) > 400)) return [];
      const rot = Math.atan2(ey - sy, ex - sx) - Math.PI / 2;
      const door = o.kind !== "window"; // a way through: a door or an open passage
      return [{ box: corners({ x: mid[0], y: mid[1], rot, w: o.width.value + (door ? 300 : 0), d: door ? 2 * Math.max(900, o.width.value) : 300 }), tall: !door }];
    });
    const walk = startWalk(poly, [...(room.holes ?? []), ...blocks], floor.openings.filter((o) => o.kind !== "window"));
    const ceil = roomHeight(floor, poly);
    const ctx: Ctx = { room, poly, blocks, zones, placed: [], walk, out: pieces, n: 0, ceil, fans: hasFans(floor.house_style, ceil), limited: 0 };
    const run: Record<RoomType, (c: Ctx) => void> = { living, bedroom, kitchen, bath, study, hall, dining, store };
    types.forEach((t) => run[t](ctx));
    if (types.some((t) => ["living", "dining", "bedroom", "study"].includes(t))) curtains(ctx, floor.openings.filter((o) => o.kind === "window"));
    types.forEach((t) => DECOR[t](ctx));
    limited += ctx.limited;
    if (!roomTypes(room.name).length) chosen.push({ room: room.id, name: room.name.split("\n")[0], type: types[0], fitted: pieces.length > before });
  }
  return { pieces, skipped, chosen, limited };
}
export function distToSeg(p: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
  const t = l2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2)) : 0;
  return dist(p, [a[0] + t * dx, a[1] + t * dy]);
}

/** The viewer's note on pieces cut to the walls. */
export const limitedNote = (n: number) => `${n} ${n === 1 ? "piece was" : "pieces were"} lowered or left out because the walls are lower than the furniture. Raise the wall height in the project parameters (2700 mm is the standard).`;

/** The viewer's note on rooms left empty (the name is one the rules do not know, or there is none). */
export const skippedNote = (n: number) => `${n} ${n === 1 ? "room has a name the rules do not know, or none, and stays" : "rooms have a name the rules do not know, or none, and stay"} empty. A room is furnished once its name says what it is, such as Bedroom or Kitchen, or once an editor picks a type under Furnish as.`;
