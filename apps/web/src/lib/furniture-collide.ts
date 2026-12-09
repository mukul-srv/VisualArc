// Walk-mode collision with staged furniture. Pure functions over the furnished piece list (plan mm), not the
// render meshes: each blocking piece is a rotated rectangle (w x d) with a height span, and the walker is a circle.
// The walker is pushed out along the rectangle's surface normal, so it slides along a piece instead of stopping dead.
import * as THREE from "three";
import type { Kind, Piece } from "./furnish";
import { WALK } from "./walk";

/** A piece's footprint in the viewer's frame (metres, plan (x, y) = three (x, -z)). `ux,uz`: unit vector of its width axis; the depth axis is (-uz, ux). */
export type Solid = { x: number; z: number; ux: number; uz: number; hx: number; hz: number; y0: number; y1: number };

const MIN_H = 0.4; // m: lower things (rugs, runners, shower trays) are walked over
// shortcut: wall art, curtains and pendants are flat on a wall or hang from the ceiling: the wall (or nothing) already stops the walker. Upgrade if a freestanding one is ever staged.
const NEVER: readonly Kind[] = ["art", "curtain", "pendant"];
const BOTTOM: Partial<Record<Kind, number>> = { "wall-cabinet": 1.4 }; // m above the floor: hangs, so only probes at or above it hit

/** The footprint of `p` standing with its feet at `y0`, or null when it never blocks. `at` overrides the plan position and `yaw` the turn (a placed group's world transform). */
export function solidOf(p: Pick<Piece, "kind" | "x" | "y" | "rot" | "w" | "d" | "h">, y0 = 0, at?: { x: number; z: number; yaw: number }): Solid | null {
  if (p.h / 1000 < MIN_H || NEVER.includes(p.kind)) return null;
  const x = at?.x ?? p.x / 1000, z = at?.z ?? -p.y / 1000, yaw = at?.yaw ?? p.rot + Math.PI / 2; // buildPiece: rotation.y = rot + 90 deg
  const bottom = y0 + (BOTTOM[p.kind] ?? 0);
  return { x, z, ux: Math.cos(yaw), uz: -Math.sin(yaw), hx: p.w / 2000, hz: p.d / 2000, y0: bottom, y1: bottom + p.h / 1000 };
}

/** Footprints of a plan's pieces (one floor, feet at `y0`). */
export const solidsOf = (pieces: readonly Piece[], y0 = 0): Solid[] => pieces.flatMap((p) => solidOf(p, y0) ?? []);

const world = new THREE.Vector3();
/** Footprints of staged furniture groups (`buildPiece` output), in world space, so floor offsets count. */
export function solidsOfGroups(groups: Iterable<THREE.Object3D>): Solid[] {
  const out: Solid[] = [];
  for (const group of groups) {
    group.updateWorldMatrix(true, true);
    for (const g of group.children) {
      const p = g.userData.piece as Piece | undefined;
      if (!p) continue;
      g.getWorldPosition(world);
      const e = g.matrixWorld.elements;
      const s = solidOf(p, world.y, { x: world.x, z: world.z, yaw: Math.atan2(-e[2], e[0]) });
      if (s) out.push(s);
    }
  }
  return out;
}

/** True when a body whose probes stand at `floorY + WALK.probeHeights` meets the solid's height span. */
export const hitsAt = (s: Solid, floorY: number) => WALK.probeHeights.some((h) => floorY + h >= s.y0 && floorY + h <= s.y1);

/** The push (dx, dz) that moves a circle of `radius` at (px, pz) out of `s`; null when clear. */
export function pushOut(s: Solid, px: number, pz: number, radius: number): [number, number] | null {
  const vx = -s.uz, vz = s.ux;
  const dx = px - s.x, dz = pz - s.z;
  const lx = dx * s.ux + dz * s.uz, lz = dx * vx + dz * vz;
  const cx = Math.max(-s.hx, Math.min(s.hx, lx)), cz = Math.max(-s.hz, Math.min(s.hz, lz));
  const ex = lx - cx, ez = lz - cz;
  const dist = Math.hypot(ex, ez);
  if (dist >= radius) return null;
  let nx: number, nz: number, k: number;
  if (dist > 1e-9) {
    [nx, nz, k] = [ex / dist, ez / dist, radius - dist];
  } else if (s.hx - Math.abs(lx) < s.hz - Math.abs(lz)) {
    [nx, nz, k] = [Math.sign(lx) || 1, 0, s.hx - Math.abs(lx) + radius]; // centre inside: out through the nearest face
  } else {
    [nx, nz, k] = [0, Math.sign(lz) || 1, s.hz - Math.abs(lz) + radius];
  }
  return [(nx * s.ux + nz * vx) * k, (nx * s.uz + nz * vz) * k];
}

/** Move `pos` (x, z) out of every solid the body meets at `floorY`; a few passes, since a push can enter a neighbour. Returns true when it moved. */
export function resolve(pos: { x: number; z: number }, solids: readonly Solid[], floorY: number, radius = WALK.radius): boolean {
  let moved = false;
  for (let pass = 0; pass < 3; pass++) {
    let any = false;
    for (const s of solids) {
      if (!hitsAt(s, floorY)) continue;
      const push = pushOut(s, pos.x, pos.z, radius);
      if (!push) continue;
      pos.x += push[0];
      pos.z += push[1];
      any = moved = true;
    }
    if (!any) break;
  }
  return moved;
}
