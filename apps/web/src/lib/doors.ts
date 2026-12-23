// Door interaction, free of the DOM so it is unit-testable.
//
// The GLB carries each door's leaf as its own node (`opening_part`, part "leaf") and the full
// opening record (span, swing, frame width) in its userData, so the leaf can be swung about its
// hinge without the viewer re-deriving any geometry rule. A double door has a second leaf node
// (`<id>-leaf-2`) hung at the other end. A door without swing data (no arc or open leaf in the
// drawing, so hinge and side are unknown) is never guessed: it does nothing.
// Windows have no swing data in the model and are not interactive.
import * as THREE from "three";
import { WALK } from "./walk";
import type { OpeningData } from "./selection";

export const DOOR = {
  speed: 2.5, // rad/s
  open: Math.PI / 2, // a door opens a quarter turn
  reach: 1.6, // m: how close the walker must be (E key / tap in walk mode)
};

type Plan = [number, number];
const TOWARD: Record<string, Plan> = { "+x": [1, 0], "-x": [-1, 0], "+y": [0, 1], "-y": [0, -1] };

/** pivot: the hinge (three.js m); angle: signed quarter turn about +Y; along: pivot -> free edge of the
 *  closed leaf; toward: the side it opens to (unit, horizontal); length: the leaf's width (m). */
export type Hinge = { pivot: THREE.Vector3; angle: number; along: THREE.Vector3; toward: THREE.Vector3; length: number };

/** A swing given as a side (diagonal hosts): hinge at the span's start or end, the leaf opening to the left or right of
 *  start -> end (plan, y up). Same rotation rule as the axis case, along the span's own direction. */
function sideHinge(o: OpeningData, side: "left" | "right"): Hinge | null {
  const [sx, sy] = o.span.start;
  const [ex, ey] = o.span.end;
  const len = Math.hypot(ex - sx, ey - sy);
  if (len < 1e-6) return null;
  const fw = o.detail?.frame_width.value ?? 0;
  const d: Plan = [(ex - sx) / len, (ey - sy) / len];
  const atStart = o.swing!.hinge === "start";
  const u: Plan = atStart ? d : [-d[0], -d[1]];
  const t: Plan = side === "left" ? [-d[1], d[0]] : [d[1], -d[0]];
  const [px, py] = atStart ? [sx + d[0] * fw, sy + d[1] * fw] : [ex - d[0] * fw, ey - d[1] * fw];
  const [ux, uz, tx, tz] = [u[0], -u[1], t[0], -t[1]];
  const angle = Math.abs(uz - tx) < 1e-9 && Math.abs(-ux - tz) < 1e-9 ? Math.PI / 2 : -Math.PI / 2;
  return { pivot: new THREE.Vector3(px / 1000, 0, -py / 1000), angle, along: new THREE.Vector3(ux, 0, uz), toward: new THREE.Vector3(tx, 0, tz), length: Math.max(0, len - 2 * fw) / 1000 };
}

/** Pivot (three.js metres, on the wall centreline) and the signed quarter-turn about +Y that swings
 *  the closed leaf towards `opens_toward`. Null when the opening has no swing record or is no door.
 *  `second`: of a double door's second leaf, hung at the other end. */
export function hingeOf(o: OpeningData, second = false): Hinge | null {
  const share = o.swing?.second_leaf;
  if (!share) return second ? null : fullHinge(o);
  const h = fullHinge(second ? { ...o, swing: { ...o.swing!, hinge: o.swing!.hinge === "start" ? "end" : "start" } } : o);
  return h && { ...h, length: h.length * (second ? share : 1 - share) };
}

/** The hinge of one leaf as wide as the opening. */
function fullHinge(o: OpeningData): Hinge | null {
  if (o.kind !== "door" || !o.swing) return null;
  const [sx, sy] = o.span.start;
  const [ex, ey] = o.span.end;
  if (!o.swing.opens_toward) return o.swing.side ? sideHinge(o, o.swing.side) : null;
  const alongX = Math.abs(ex - sx) >= Math.abs(ey - sy);
  const fw = o.detail?.frame_width.value ?? 0; // the leaf is hung inside the frame
  const lo = alongX ? Math.min(sx, ex) : Math.min(sy, ey);
  const hi = alongX ? Math.max(sx, ex) : Math.max(sy, ey);
  const hingeAtStart = o.swing.hinge === "start";
  const a = hingeAtStart ? lo + fw : hi - fw; // along the wall, plan mm
  const u: Plan = alongX ? [hingeAtStart ? 1 : -1, 0] : [0, hingeAtStart ? 1 : -1]; // pivot -> free edge, plan
  const t = Object.hasOwn(TOWARD, o.swing.opens_toward) ? TOWARD[o.swing.opens_toward] : undefined;
  if (!t) return null;
  // plan (x, y) -> three (x, -y); rotation about +Y by q maps (x, z) to (x cos q + z sin q, -x sin q + z cos q)
  const [ux, uz] = [u[0], -u[1]];
  const [tx, tz] = [t[0], -t[1]];
  const angle = Math.abs(uz - tx) < 1e-9 && Math.abs(-ux - tz) < 1e-9 ? Math.PI / 2 : -Math.PI / 2;
  const [px, py] = alongX ? [a, (sy + ey) / 2] : [(sx + ex) / 2, a];
  return {
    pivot: new THREE.Vector3(px / 1000, 0, -py / 1000),
    angle,
    along: new THREE.Vector3(ux, 0, uz),
    toward: new THREE.Vector3(tx, 0, tz),
    length: Math.max(0, hi - lo - 2 * fw) / 1000,
  };
}

export type Door = {
  opening: OpeningData;
  leaf: THREE.Mesh;
  pivot: THREE.Group;
  hinge: Hinge;
  root?: THREE.Object3D; // the floor model it belongs to: its plan offset moves the door in the world
  open: boolean; // the target state
  angle: number; // current, 0 = closed
  mate?: Door; // the other leaf of a double door: they open and close together
};

/** Every door leaf in the model with swing data, re-hung on a pivot at its hinge. */
export function buildDoors(model: THREE.Object3D): Door[] {
  const leaves: THREE.Mesh[] = [];
  model.updateWorldMatrix(true, true);
  model.traverse((o) => {
    const ud = o.userData;
    if (ud?.type === "opening_part" && ud.part === "leaf" && ud.opening && (o as THREE.Mesh).isMesh) leaves.push(o as THREE.Mesh);
  });
  const doors: Door[] = [];
  for (const leaf of leaves) {
    // (collected first: re-parenting while traversing would visit the leaf again under its pivot)
    const opening = leaf.userData.opening as OpeningData;
    const hinge = hingeOf(opening, leaf.userData.id === `${opening.id}-leaf-2`);
    if (!hinge) continue;
    const pivot = new THREE.Group();
    pivot.position.copy(hinge.pivot);
    (leaf.parent ?? model).add(pivot);
    pivot.updateMatrixWorld(true);
    pivot.attach(leaf); // keeps the leaf where it is, now rotating about the hinge
    const door: Door = { opening, leaf, pivot, hinge, root: model, open: false, angle: 0 };
    const mate = doorFor(doors, opening.id);
    if (mate) [mate.mate, door.mate] = [door, mate];
    doors.push(door);
  }
  return doors;
}

/** Why an opening cannot be toggled (shown to the user), or null when it can. */
export function whyNoToggle(o: OpeningData | null | undefined, doors: Door[]): string | null {
  if (!o || o.kind === "opening") return null; // an open passage has nothing to move
  if (o.kind === "window") return "Windows do not open in this model (no hinge or sliding data).";
  if (!doors.some((d) => d.opening.id === o.id)) return "The drawing shows no swing arc or open leaf for this door, so its hinge side is unknown and it stays closed.";
  return null;
}

export const doorFor = (doors: Door[], id: string) => doors.find((d) => d.opening.id === id) ?? null;

export function toggle(d: Door): void {
  d.open = !d.open;
  if (d.mate) d.mate.open = d.open;
}

/** Advance every door's leaf towards its target; true when anything moved. */
export function animate(doors: Door[], dt: number): boolean {
  let moved = false;
  for (const d of doors) {
    const goal = d.open ? DOOR.open : 0;
    if (d.angle === goal) continue;
    const step = DOOR.speed * dt;
    d.angle = d.angle < goal ? Math.min(goal, d.angle + step) : Math.max(goal, d.angle - step);
    d.pivot.rotation.y = d.hinge.angle * (d.angle / DOOR.open);
    d.pivot.updateMatrixWorld(true);
    moved = true;
  }
  return moved;
}

/** A closed door is solid; one that is open (or opening) is passable at once, so a walker is never
 *  caught in a leaf that is still swinging. */
export const blocking = (doors: Door[]) => doors.filter((d) => !d.open).map((d) => d.leaf);

/** A world point in the plan frame the door's coordinates are in (its floor model may be offset). */
const local = (d: Door, p: THREE.Vector3) => (d.root ? new THREE.Vector3(p.x - d.root.position.x, p.y, p.z - d.root.position.z) : p);

/** Horizontal distance (m) from `p` to the door's opening (its span on the wall centreline). */
export function distanceToOpening(d: Door, p0: THREE.Vector3): number {
  const p = local(d, p0);
  const [sx, sy] = d.opening.span.start;
  const [ex, ey] = d.opening.span.end;
  const a = new THREE.Vector2(sx / 1000, -sy / 1000);
  const b = new THREE.Vector2(ex / 1000, -ey / 1000);
  const q = new THREE.Vector2(p.x, p.z);
  return new THREE.Line3(new THREE.Vector3(a.x, 0, a.y), new THREE.Vector3(b.x, 0, b.y))
    .closestPointToPoint(new THREE.Vector3(q.x, 0, q.y), true, new THREE.Vector3())
    .distanceTo(new THREE.Vector3(q.x, 0, q.y));
}

export function nearestDoor(doors: Door[], p: THREE.Vector3, reach = DOOR.reach): Door | null {
  let best: Door | null = null;
  let bd = reach;
  for (const d of doors) {
    const dist = distanceToOpening(d, p);
    if (dist <= bd) [best, bd] = [d, dist];
  }
  return best;
}

/** A door only closes when the walker is clear of the whole sweep of each leaf: the quarter disc about the
 *  hinge, as wide as the leaf, from the closed position (in the doorway) to the open one (to the
 *  side it opens to), plus the body radius. Anywhere else, even right next to the door, it can close. */
export const canClose = (d: Door, p: THREE.Vector3): boolean => clearOf(d, p) && (!d.mate || clearOf(d.mate, p));

function clearOf(d: Door, p0: THREE.Vector3): boolean {
  const p = local(d, p0);
  const { pivot, along, toward, length } = d.hinge;
  const w = new THREE.Vector3(p.x - pivot.x, 0, p.z - pivot.z);
  const r = WALK.radius;
  const inSweep = w.dot(along) >= -r && w.dot(toward) >= -r && w.length() <= length + r;
  return !inSweep;
}
