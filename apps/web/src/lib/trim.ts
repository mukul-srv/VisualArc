// Staged trim: skirting along room edges, casings (and window sill boards) on both wall faces around openings.
// Viewer-only decor derived from the canonical floor: never picked, measured, saved or exported. The engine's own
// frames sit inside the apertures; everything here sits outside them, on the wall faces.
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { Pt, RoomIn } from "./furnish";

type Value = { value: number };
type Line = { start: Pt; end: Pt };
export type TrimFloor = {
  rooms: RoomIn[];
  walls?: { id: string; centreline?: Line; thickness?: Value | null; height?: Value | null }[];
  openings: { wall_id: string; kind: string; span: Line; height: Value; sill_height: Value }[];
};
/** One box in plan mm: centre, direction of its length, and its bottom and top above the finished floor. */
export type Board = { x: number; y: number; angle: number; len: number; depth: number; z0: number; z1: number };

export const TRIM = { skirtH: 80, skirtD: 12, casingW: 70, casingD: 15, sillH: 30, sillD: 40 }; // mm
const MIN = 5; // mm: slivers are not drawn
const PARALLEL = 0.02; // sine of the largest angle between an opening and the room edge it interrupts
const FACE_TOL = 20; // mm

/** A line as a local frame: distance along it and to its left. */
function frame(a: Pt, b: Pt) {
  const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const u: Pt = [(b[0] - a[0]) / len, (b[1] - a[1]) / len];
  return {
    len,
    u,
    angle: Math.atan2(u[1], u[0]),
    along: (p: Pt) => (p[0] - a[0]) * u[0] + (p[1] - a[1]) * u[1],
    left: (p: Pt) => (p[1] - a[1]) * u[0] - (p[0] - a[0]) * u[1],
    at: (s: number, off: number): Pt => [a[0] + u[0] * s - u[1] * off, a[1] + u[1] * s + u[0] * off],
  };
}
const signedArea = (p: Pt[]) => p.reduce((s, a, i) => s + (a[0] * p[(i + 1) % p.length][1] - p[(i + 1) % p.length][0] * a[1]), 0);
const range = (a: number, b: number): [number, number] => [Math.min(a, b), Math.max(a, b)];

type Rect = { s0: number; s1: number; z0: number; z1: number }; // along a wall x height
/** `r` minus `hole`: what is left is up to four rectangles. */
function subtract(r: Rect, hole: Rect): Rect[] {
  if (hole.s0 >= r.s1 || hole.s1 <= r.s0 || hole.z0 >= r.z1 || hole.z1 <= r.z0) return [r];
  const s0 = Math.max(r.s0, hole.s0), s1 = Math.min(r.s1, hole.s1);
  return [
    { ...r, s1: s0 },
    { ...r, s0: s1 },
    { s0, s1, z0: r.z0, z1: hole.z0 },
    { s0, s1, z0: hole.z1, z1: r.z1 },
  ].filter((p) => p.s1 - p.s0 >= MIN && p.z1 - p.z0 >= MIN);
}

/** `skipped`: openings whose wall has no known thickness. They get no casing (the face is unknown) and, rather than
 *  run skirting across a doorway, every parallel room edge behind which they could lie is cut where they are. */
export function trimBoards(floor: TrimFloor): { boards: Board[]; skipped: number } {
  const boards: Board[] = [];
  const walls = new Map((floor.walls ?? []).map((w) => [w.id, w]));
  const openings = floor.openings.map((o) => {
    const t = walls.get(o.wall_id)?.thickness?.value;
    return { ...o, t: t && t > 0 ? t : null, z0: o.sill_height.value, z1: o.sill_height.value + o.height.value };
  });

  for (const room of floor.rooms) {
    [room.polygon, ...(room.holes ?? [])].forEach((ring, k) => {
      if (ring.length < 3) return;
      // the room is left of a counter-clockwise outline and of a clockwise hole
      const side = Math.sign(signedArea(ring)) * (k === 0 ? 1 : -1);
      ring.forEach((a, i) => {
        const edge = frame(a, ring[(i + 1) % ring.length]);
        if (!(edge.len >= MIN)) return;
        let keep: [number, number][] = [[0, edge.len]];
        for (const o of openings) {
          if (o.z0 >= TRIM.skirtH) continue;
          const span = frame(o.span.start, o.span.end);
          if (!(Math.abs(edge.u[0] * span.u[1] - edge.u[1] * span.u[0]) < PARALLEL)) continue;
          const into = side * edge.left(span.at(span.len / 2, 0)); // the wall is behind the face: zero or less
          if (into > FACE_TOL || (o.t !== null && into < -o.t / 2 - FACE_TOL)) continue;
          const [lo, hi] = range(edge.along(o.span.start), edge.along(o.span.end));
          const c0 = lo - TRIM.casingW, c1 = hi + TRIM.casingW;
          keep = keep.flatMap(([s0, s1]): [number, number][] =>
            c1 <= s0 || c0 >= s1 ? [[s0, s1]] : [[s0, c0], [c1, s1]].filter(([x, y]) => y - x >= MIN) as [number, number][]);
        }
        for (const [s0, s1] of keep) {
          const [x, y] = edge.at((s0 + s1) / 2, (side * TRIM.skirtD) / 2);
          boards.push({ x, y, angle: edge.angle, len: s1 - s0, depth: TRIM.skirtD, z0: 0, z1: TRIM.skirtH });
        }
      });
    });
  }

  let skipped = 0;
  for (const o of openings) {
    const span = frame(o.span.start, o.span.end);
    if (o.t === null || !(span.len > 0)) {
      skipped++;
      continue;
    }
    const wall = walls.get(o.wall_id)!;
    // shortcut: casings stop at the end of their own wall piece, so a jamb that would continue onto a junction
    // face is dropped; join collinear pieces here if that shows.
    const ends = wall.centreline ? range(span.along(wall.centreline.start), span.along(wall.centreline.end)) : [-Infinity, Infinity];
    const top = wall.height?.value ?? Infinity;
    const neighbours: Rect[] = openings
      .filter((p) => p !== o && p.wall_id === o.wall_id)
      .map((p) => {
        const [s0, s1] = range(span.along(p.span.start), span.along(p.span.end));
        return { s0, s1, z0: p.z0, z1: p.z1 };
      });
    const window = o.kind === "window";
    const w = TRIM.casingW;
    const parts: (Rect & { depth: number })[] = [
      { s0: -w, s1: 0, z0: o.z0, z1: o.z1, depth: TRIM.casingD },
      { s0: span.len, s1: span.len + w, z0: o.z0, z1: o.z1, depth: TRIM.casingD },
      { s0: -w, s1: span.len + w, z0: o.z1, z1: o.z1 + w, depth: TRIM.casingD },
      ...(window ? [{ s0: -w, s1: span.len + w, z0: o.z0 - TRIM.sillH, z1: o.z0, depth: TRIM.sillD }] : []),
    ];
    for (const part of parts) {
      const clipped = { s0: Math.max(part.s0, ends[0]), s1: Math.min(part.s1, ends[1]), z0: Math.max(part.z0, 0), z1: Math.min(part.z1, top) };
      if (clipped.s1 - clipped.s0 < MIN || clipped.z1 - clipped.z0 < MIN) continue;
      for (const r of neighbours.reduce<Rect[]>((rs, hole) => rs.flatMap((x) => subtract(x, hole)), [clipped])) {
        for (const face of [1, -1]) {
          const [x, y] = span.at((r.s0 + r.s1) / 2, face * (o.t / 2 + part.depth / 2));
          boards.push({ x, y, angle: span.angle, len: r.s1 - r.s0, depth: part.depth, z0: r.z0, z1: r.z1 });
        }
      }
    }
  }
  return { boards, skipped };
}

/** All of a floor's boards as one mesh (one draw call), in the floor root's frame. `userData.cut`: the cutaway clips it. */
export function buildTrim(floor: TrimFloor, y0: number, colour: string): { group: THREE.Group; skipped: number } {
  const { boards, skipped } = trimBoards(floor);
  const group = new THREE.Group();
  group.name = "staged-trim";
  group.userData = { decor: true, trim: true };
  if (boards.length) {
    const parts = boards.map((b) =>
      new THREE.BoxGeometry(b.len / 1000, (b.z1 - b.z0) / 1000, b.depth / 1000)
        .rotateY(b.angle) // plan (x, y) is three (x, -y), so the plan angle is the yaw
        .translate(b.x / 1000, y0 + (b.z0 + b.z1) / 2000, -b.y / 1000));
    const mesh = new THREE.Mesh(mergeGeometries(parts), new THREE.MeshStandardMaterial({ color: colour, roughness: 0.55 }));
    parts.forEach((p) => p.dispose());
    mesh.userData = { decor: true, cut: true };
    mesh.receiveShadow = true;
    mesh.raycast = () => {};
    group.add(mesh);
  }
  return { group, skipped };
}
