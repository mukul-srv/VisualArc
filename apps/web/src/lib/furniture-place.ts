// Where an edited piece may stand: no new overlap with another piece, and wall-hung kinds flat on a wall. Pure.
import { corners, dist, keepOuts, overlap, simplify, type FloorIn, type Kind, type OpeningIn, type Piece, type Pt, type RoomIn } from "./furnish";
import { fits, inRoom, keepInRoom } from "./furniture-edits";

export const HUNG: readonly Kind[] = ["wall-cabinet", "art", "curtain"];
const FLAT: readonly Kind[] = ["rug", "runner", "shower", "pendant"]; // lie flat or hang from the ceiling
const SEATS: readonly Kind[] = ["chair", "stool"];
const TABLES: readonly Kind[] = ["dining-table", "desk", "island"]; // seats tuck under these
const BOTTOM: Partial<Record<Kind, number>> = { "wall-cabinet": 1400, art: 1200 }; // mm above the floor

export type Spot = { x: number; y: number; rot: number };
type Body = Pick<Piece, "kind" | "x" | "y" | "rot" | "w" | "d" | "h">;
/** What else is on the floor: the other pieces, the footprints of stairs and columns, the doors and windows. */
export type Site = { others: readonly Body[]; blocks: Pt[][]; openings: readonly OpeningIn[] };
export const siteOf = (floor: FloorIn | undefined, others: readonly Body[]): Site => ({ others, blocks: floor ? keepOuts(floor) : [], openings: floor?.openings ?? [] });

const foot = (p: Body) => corners({ ...p, w: p.w - 10, d: p.d - 10 }); // 5 mm in: pieces may touch

export function clashes(a: Body, b: Body): boolean {
  if (FLAT.includes(a.kind) || FLAT.includes(b.kind)) return false;
  // a curtain falls behind the furniture under its window
  if ((a.kind === "curtain" || b.kind === "curtain") && !(HUNG.includes(a.kind) && HUNG.includes(b.kind))) return false;
  if ((SEATS.includes(a.kind) && TABLES.includes(b.kind)) || (SEATS.includes(b.kind) && TABLES.includes(a.kind))) return false;
  const ya = BOTTOM[a.kind] ?? 0, yb = BOTTOM[b.kind] ?? 0;
  return ya < yb + b.h && yb < ya + a.h && overlap(foot(a), foot(b));
}

/** True when the piece may go there. An overlap it already has at `was` does not count: it can always be edited out. */
export function isClear(site: Site, next: Body, was?: Body): boolean {
  if (site.others.some((o) => clashes(next, o) && !(was && clashes(was, o)))) return false;
  if (FLAT.includes(next.kind)) return true;
  const on = (p: Body, k: Pt[]) => overlap(foot(p), k);
  return !site.blocks.some((k) => on(next, k) && !(was && on(was, k)));
}

/** A door takes everything off the wall; a window also takes art and cabinets (curtains belong there). */
function overOpening(site: Site, b: Body): boolean {
  return site.openings.some((o) => {
    if (b.kind === "curtain" && o.kind === "window") return false;
    const [sx, sy] = o.span.start, [ex, ey] = o.span.end;
    const zone = corners({ x: (sx + ex) / 2, y: (sy + ey) / 2, rot: Math.atan2(ey - sy, ex - sx) - Math.PI / 2, w: o.width.value, d: 600 });
    return overlap(foot(b), zone);
  });
}

/** Spots with the back flat on a wall of the room, facing in. */
function wallSpots(room: RoomIn, b: Body): Spot[] {
  const out: Spot[] = [];
  for (const ring of [room.polygon, ...(room.holes ?? [])].map(simplify)) {
    ring.forEach((p, i) => {
      const q = ring[(i + 1) % ring.length];
      const len = dist(p, q);
      if (len < b.w) return;
      const ex = (q[0] - p[0]) / len, ey = (q[1] - p[1]) / len;
      let nx = -ey, ny = ex;
      if (!inRoom(room, [(p[0] + q[0]) / 2 + nx * 20, (p[1] + q[1]) / 2 + ny * 20])) [nx, ny] = [-nx, -ny];
      const near = Math.max(b.w / 2, Math.min(len - b.w / 2, (b.x - p[0]) * ex + (b.y - p[1]) * ey));
      const ts = [near, len - b.w / 2];
      for (let t = b.w / 2; t < len - b.w / 2; t += 50) ts.push(t);
      for (const t of ts) out.push({ x: p[0] + ex * t + nx * (b.d / 2 + 5), y: p[1] + ey * t + ny * (b.d / 2 + 5), rot: Math.atan2(ny, nx) });
    });
  }
  return out;
}

/** A grid over the room, at the wanted turn and across it. */
function floorSpots(room: RoomIn, b: Body): Spot[] {
  const xs = room.polygon.map((p) => p[0]), ys = room.polygon.map((p) => p[1]);
  const out: Spot[] = [];
  for (const rot of [b.rot, b.rot + Math.PI / 2])
    for (let x = Math.min(...xs); x <= Math.max(...xs); x += 100)
      for (let y = Math.min(...ys); y <= Math.max(...ys); y += 100) out.push({ x, y, rot });
  return out;
}

/** The nearest spot to the piece's own where it may stand in the room, or null when there is none. */
export function placeNear(room: RoomIn, b: Body, site: Site, was?: Body): Spot | null {
  const hung = HUNG.includes(b.kind);
  const ok = (s: Spot) => {
    const next = { ...b, ...s };
    return fits(room, next) && isClear(site, next, was) && !(hung && overOpening(site, next));
  };
  if (!hung) {
    const here = { ...keepInRoom(room, b), rot: b.rot };
    if (ok(here)) return here;
  }
  const near = (s: Spot) => dist([s.x, s.y], [b.x, b.y]) + (s.rot === b.rot || hung ? 0 : 1); // a tie keeps the turn
  return (hung ? wallSpots(room, b) : floorSpots(room, b)).sort((m, n) => near(m) - near(n)).find(ok) ?? null;
}
