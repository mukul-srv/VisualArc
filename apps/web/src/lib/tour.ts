// A walking tour of one floor, from its canonical rooms and openings (plan mm). Pure: no three.js.
// Inside a room the path is a grid search kept off the walls, then straightened; walls are crossed only
// through an opening, straight across at its middle. A room no such crossing reaches is listed, never forced.
// shortcut: staged furniture is ignored (walking passes through it too), route around it if that jars.
import { inside, type Pt } from "./furnish";
import { WALK } from "./walk";

export type TourFloor = {
  rooms: { id: string; name: string; polygon: Pt[]; holes?: Pt[][] }[];
  openings: { id: string; wall_id: string; span: { start: Pt; end: Pt }; sill_height?: { value: number } | null; height?: { value: number } | null }[];
  walls?: { id: string; thickness: { value: number } }[];
  columns?: { polygon?: Pt[] | null; centre?: Pt | null; radius?: { value: number } | null }[];
  stairs?: { polygon: Pt[] }[];
  ramps?: { polygon: Pt[] }[];
};
/** `door`: the opening crossed by the step from this point to the next. */
export type TourPoint = { at: Pt; door?: string };
/** `index`: the point of `points` that is this room's centre. */
export type TourStop = { room: string; name: string; index: number };
export type Tour = { points: TourPoint[]; stops: TourStop[]; unreachable: { id: string; name: string }[] };

const BODY = WALK.radius * 1000;
export const TIGHT = 150; // mm: the least clearance accepted in a narrow spot
const CELL = 100;

/** Floor-level sill and a head above the walker's highest probe: what walk mode lets through (lib/walk.ts). */
export function passable(o: TourFloor["openings"][number]): boolean {
  const sill = o.sill_height?.value;
  const height = o.height?.value;
  if (sill === undefined || height === undefined) return false;
  const width = Math.hypot(o.span.end[0] - o.span.start[0], o.span.end[1] - o.span.start[1]);
  return sill <= 50 && sill + height > Math.max(...WALK.probeHeights) * 1000 && width >= 2 * BODY;
}

function toSegment(p: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
}

type Area = { poly: Pt[]; rings: Pt[][] };
/** Distance (mm) to the nearest wall or obstacle; -1 outside the room. */
function clearance(r: Area, p: Pt): number {
  if (!inside(p, r.poly) || r.rings.some((h) => inside(p, h))) return -1;
  let best = Infinity;
  for (const ring of [r.poly, ...r.rings]) ring.forEach((a, i) => (best = Math.min(best, toSegment(p, a, ring[(i + 1) % ring.length]))));
  return best;
}

type Grid = Area & { x0: number; y0: number; nx: number; ny: number; cell: number; clear: Float64Array };
export function gridOf(r: Area): Grid {
  const xs = r.poly.map((p) => p[0]), ys = r.poly.map((p) => p[1]);
  const x0 = Math.min(...xs), y0 = Math.min(...ys);
  const w = Math.max(...xs) - x0, h = Math.max(...ys) - y0;
  const cell = Math.max(CELL, w / 400, h / 400);
  const nx = Math.floor(w / cell) + 1, ny = Math.floor(h / cell) + 1;
  const clear = new Float64Array(nx * ny);
  for (let i = 0; i < clear.length; i++) clear[i] = clearance(r, [x0 + ((i % nx) + 0.5) * cell, y0 + (Math.floor(i / nx) + 0.5) * cell]);
  return { ...r, x0, y0, nx, ny, cell, clear };
}
const centreOf = (g: Grid, i: number): Pt => [g.x0 + ((i % g.nx) + 0.5) * g.cell, g.y0 + (Math.floor(i / g.nx) + 0.5) * g.cell];

/** The nearest of the `ok` cells reachable from `p` in a straight clear line, however far; -1 when none is. */
export function nearest(g: Grid, p: Pt, ok: (i: number) => boolean): number {
  // linear min scan: the closest cell is usually in sight; only when it is not, a min-heap gives the next ones
  const dist = (i: number) => Math.hypot(g.x0 + ((i % g.nx) + 0.5) * g.cell - p[0], g.y0 + (Math.floor(i / g.nx) + 0.5) * g.cell - p[1]);
  let best = -1, bd = Infinity;
  const take = (i: number) => {
    if (!ok(i)) return;
    const di = dist(i);
    if (di < bd || (di === bd && i < best)) [best, bd] = [i, di];
  };
  const cx = Math.floor((p[0] - g.x0) / g.cell), cy = Math.floor((p[1] - g.y0) / g.cell);
  if (cx < 0 || cy < 0 || cx >= g.nx || cy >= g.ny) {
    for (let i = 0; i < g.clear.length; i++) take(i);
  } else {
    // square rings of cells around p's own, outwards: ring r is at least r - 0.5 cells away, so stop once the best is nearer
    for (let r = 0, last = Math.max(g.nx, g.ny); r <= last && bd >= (r - 0.5) * g.cell; r++) {
      for (let y = Math.max(0, cy - r); y <= Math.min(g.ny - 1, cy + r); y++) {
        if (Math.abs(y - cy) === r) {
          for (let x = Math.max(0, cx - r); x <= Math.min(g.nx - 1, cx + r); x++) take(y * g.nx + x);
        } else {
          if (cx - r >= 0) take(y * g.nx + cx - r);
          if (cx + r < g.nx) take(y * g.nx + cx + r);
        }
      }
    }
  }
  if (best < 0 || sight(g, p, centreOf(g, best), TIGHT)) return best;
  const d: number[] = [], id: number[] = [];
  const down = (k: number, n: number) => {
    for (;;) {
      let m = k;
      for (const c of [2 * k + 1, 2 * k + 2]) if (c < n && (d[c] < d[m] || (d[c] === d[m] && id[c] < id[m]))) m = c; // ties keep the lower cell, as a stable sort did
      if (m === k) return;
      [d[k], d[m], id[k], id[m]] = [d[m], d[k], id[m], id[k]];
      k = m;
    }
  };
  for (let i = 0; i < g.clear.length; i++) {
    if (!ok(i)) continue;
    d.push(dist(i));
    id.push(i);
  }
  for (let n = d.length, k = (n >> 1) - 1; k >= 0; k--) down(k, n);
  for (let n = d.length; n > 0; n--) {
    if (sight(g, p, centreOf(g, id[0]), TIGHT)) return id[0];
    d[0] = d[n - 1]; id[0] = id[n - 1];
    d.pop(); id.pop();
    down(0, n - 1);
  }
  return -1;
}

/** Shortest paths over the free cells from the one nearest `from`; cells closer to a wall than the body cost more. */
function flood(g: Grid, from: Pt) {
  const cost = new Float64Array(g.clear.length).fill(Infinity);
  const prev = new Int32Array(g.clear.length).fill(-1);
  const start = nearest(g, from, (i) => g.clear[i] >= TIGHT);
  const heap: [number, number][] = [];
  const push = (c: number, i: number) => {
    let at = heap.push([c, i]) - 1;
    for (let up = (at - 1) >> 1; at > 0 && heap[up][0] > c; at = up, up = (at - 1) >> 1) heap[at] = heap[up];
    heap[at] = [c, i];
  };
  const pop = () => {
    const top = heap[0], last = heap.pop()!;
    if (heap.length) {
      let at = 0;
      for (let k = 1; k < heap.length; k = 2 * at + 1) {
        if (k + 1 < heap.length && heap[k + 1][0] < heap[k][0]) k++;
        if (heap[k][0] >= last[0]) break;
        heap[at] = heap[k];
        at = k;
      }
      heap[at] = last;
    }
    return top;
  };
  if (start >= 0) push((cost[start] = 0), start);
  while (heap.length) {
    const [c, i] = pop();
    if (c > cost[i]) continue;
    const x = i % g.nx, y = Math.floor(i / g.nx);
    for (let dx = -1; dx <= 1; dx++)
      for (let dy = -1; dy <= 1; dy++) {
        const ax = x + dx, ay = y + dy, j = ay * g.nx + ax;
        if ((!dx && !dy) || ax < 0 || ay < 0 || ax >= g.nx || ay >= g.ny || g.clear[j] < TIGHT) continue;
        const next = c + Math.hypot(dx, dy) * (1 + (20 * Math.max(0, BODY - g.clear[j])) / BODY);
        if (next >= cost[j]) continue;
        cost[j] = next;
        prev[j] = i;
        push(next, j);
      }
  }
  return { cost, prev };
}

/** Every point of a-b keeps `need` clearance. */
export function sight(r: Area, a: Pt, b: Pt, need: number): boolean {
  const n = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 50));
  for (let k = 0; k <= n; k++) if (clearance(r, [a[0] + ((b[0] - a[0]) * k) / n, a[1] + ((b[1] - a[1]) * k) / n]) < need - 1e-6) return false;
  return true;
}

/** The path from `from` to `to` inside the room (both ends included), or null when there is no way. */
function route(g: Grid, from: Pt, to: Pt): Pt[] | null {
  const { cost, prev } = flood(g, from);
  const end = nearest(g, to, (i) => cost[i] < Infinity);
  if (end < 0) return null;
  const cells: number[] = [];
  for (let i = end; i >= 0; i = prev[i]) cells.push(i);
  const raw = [from, ...cells.reverse().map((i) => centreOf(g, i)), to];
  const clear = raw.map((p) => clearance(g, p));
  // straighten: keep going while the shortcut is no closer to a wall than the stretch it replaces
  const out = [from];
  for (let i = 0; i < raw.length - 1; ) {
    let j = i + 1;
    let need = Math.min(BODY, clear[i], clear[j]);
    while (j + 1 < raw.length && sight(g, raw[i], raw[j + 1], Math.min(need, clear[j + 1]))) need = Math.min(need, clear[++j]);
    out.push(raw[j]);
    i = j;
  }
  return out;
}

/** A point well inside the room (among those reachable from `from`, when given): clear of walls, near the middle. */
function middle(g: Grid, from?: Pt): Pt | null {
  const reach = from && flood(g, from).cost;
  const ok = (i: number) => g.clear[i] >= TIGHT && (!reach || reach[i] < Infinity);
  let most = 0;
  g.clear.forEach((c, i) => ok(i) && (most = Math.max(most, c)));
  const want = Math.min(most, 1000) * 0.9;
  let a = 0, cx = 0, cy = 0;
  g.poly.forEach((p, i) => {
    const q = g.poly[(i + 1) % g.poly.length], k = p[0] * q[1] - q[0] * p[1];
    a += k;
    cx += (p[0] + q[0]) * k;
    cy += (p[1] + q[1]) * k;
  });
  const mid: Pt = a ? [cx / (3 * a), cy / (3 * a)] : g.poly[0];
  let best: Pt | null = null, near = Infinity;
  g.clear.forEach((c, i) => {
    if (!ok(i) || c < want) return;
    const p = centreOf(g, i);
    const d = Math.hypot(p[0] - mid[0], p[1] - mid[1]);
    if (d < near) [best, near] = [p, d];
  });
  return best;
}

function obstacles(f: TourFloor): Pt[][] {
  const columns = (f.columns ?? []).flatMap((c): Pt[][] => {
    if (c.polygon) return [c.polygon];
    if (!c.centre || !c.radius) return [];
    const [x, y] = c.centre, r = c.radius.value / Math.cos(Math.PI / 8);
    return [Array.from({ length: 8 }, (_, k): Pt => [x + r * Math.cos((k * Math.PI) / 4), y + r * Math.sin((k * Math.PI) / 4)])];
  });
  return [...columns, ...[...(f.stairs ?? []), ...(f.ramps ?? [])].map((s) => s.polygon)];
}

type Side = { room: number; at: Pt };
type Link = { opening: string; a: Side; b: Side };

/** The room on one side of an opening, with a standing point straight out from its middle. */
function side(rooms: Area[], mid: Pt, n: Pt, reach: number): Side | null {
  const out = (d: number): Pt => [mid[0] + n[0] * d, mid[1] + n[1] * d];
  for (let face = 10; face <= reach; face += 10) {
    const room = rooms.findIndex((r) => inside(out(face), r.poly) && !r.rings.some((h) => inside(out(face), h)));
    if (room < 0) continue;
    for (const off of [BODY, 200, TIGHT]) {
      const at = out(face + off); // `face` is at most 10 mm past the wall face
      if (clearance(rooms[room], at) >= TIGHT) return { room, at };
    }
    return null;
  }
  return null;
}

export function planTour(floor: TourFloor): Tour {
  const extra = obstacles(floor);
  const areas: Area[] = floor.rooms.map((r) => ({ poly: r.polygon, rings: [...(r.holes ?? []), ...extra] }));
  const links = floor.openings.filter(passable).flatMap((o): Link[] => {
    const [s, e] = [o.span.start, o.span.end];
    const len = Math.hypot(e[0] - s[0], e[1] - s[1]);
    const n: Pt = [-(e[1] - s[1]) / len, (e[0] - s[0]) / len];
    const mid: Pt = [(s[0] + e[0]) / 2, (s[1] + e[1]) / 2];
    const thickness = floor.walls?.find((w) => w.id === o.wall_id)?.thickness.value;
    const reach = thickness === undefined ? 600 : thickness / 2 + 100;
    const a = side(areas, mid, [-n[0], -n[1]], reach), b = side(areas, mid, n, reach);
    return a && b && a.room !== b.room ? [{ opening: o.id, a, b }] : [];
  });

  const grids = new Map<number, Grid>();
  const grid = (i: number) => grids.get(i) ?? grids.set(i, gridOf(areas[i])).get(i)!;
  const points: TourPoint[] = [];
  const stops: TourStop[] = [];
  const seen = new Set<number>();
  const go = (path: Pt[]) => path.slice(1).forEach((at) => points.push({ at }));
  const cross = (opening: string, to: Pt) => {
    points[points.length - 1] = { ...points[points.length - 1], door: opening };
    points.push({ at: to });
  };

  /** `here` is the current end of `points`, in room `i`. */
  const visit = (i: number, here: Pt) => {
    seen.add(i);
    const centre = middle(grid(i), here);
    const arrive = centre && route(grid(i), here, centre);
    if (!centre || !arrive) return;
    go(arrive);
    stops.push({ room: floor.rooms[i].id, name: floor.rooms[i].name, index: points.length - 1 });
    for (const l of links) {
      const [from, to] = l.a.room === i ? [l.a, l.b] : l.b.room === i ? [l.b, l.a] : [null, null];
      if (!from || !to || seen.has(to.room)) continue;
      const out = route(grid(i), centre, from.at);
      if (!out) continue;
      go(out);
      cross(l.opening, to.at);
      const before = stops.length;
      visit(to.room, to.at);
      // back through the same door, from wherever the visit ended (the far room's centre)
      const far = stops[before] && points[stops[before].index].at;
      const home = far && route(grid(to.room), far, to.at);
      if (home) go(home);
      cross(l.opening, from.at);
      go(route(grid(i), from.at, centre) ?? [from.at, ...out.slice().reverse()]);
    }
  };

  // the walk spawns in the largest room, so the tour starts there
  const size = (p: Pt[]) => Math.abs(p.reduce((s, a, i) => s + a[0] * p[(i + 1) % p.length][1] - p[(i + 1) % p.length][0] * a[1], 0));
  const start = areas
    .map((r, i) => ({ i, size: size(r.poly) }))
    .sort((a, b) => b.size - a.size)
    .map(({ i }) => ({ i, at: middle(grid(i)) }))
    .find((r) => r.at);
  if (start?.at) {
    points.push({ at: start.at });
    visit(start.i, start.at);
  }
  points.length = stops.length ? stops[stops.length - 1].index + 1 : 0; // no walk back after the last room
  const visited = new Set(stops.map((s) => s.room));
  return { points, stops, unreachable: floor.rooms.filter((r) => !visited.has(r.id)).map(({ id, name }) => ({ id, name })) };
}
