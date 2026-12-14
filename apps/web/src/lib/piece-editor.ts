// Pointer editing of staged furniture in the 3D view: tap a piece to select it, drag it over the floor. The
// gesture belongs to the editor (the orbit controls are held off) from pointer down on a piece until it lifts; a
// drag keeps the footprint inside its room and off other pieces (wall-hung kinds slide along the walls) and commits
// one move when it ends. A piece behind a wall cannot be picked. What is selected and every change
// are the host's business (callbacks): this file only reads the pieces' groups and moves the live one while dragging.
import * as THREE from "three";
import { SIZES, type FloorIn, type Kind, type Piece, type Pt, type RoomIn } from "./furnish";
import { keepInRoom } from "./furniture-edits";
import { HUNG, isClear, placeNear, siteOf, type Spot } from "./furniture-place";
import { surfaceDistance } from "./pick";

export type Selected = { floor: string; piece: Piece; room?: RoomIn };
type Opts = {
  canvas: HTMLElement;
  camera: () => THREE.Camera;
  controls: { enabled: boolean };
  groups: () => Iterable<THREE.Object3D>; // staged furniture groups, each with userData.floorId
  enabled: () => boolean; // false while walking or measuring, or for someone who may not edit
  walking: () => boolean; // the walker owns the orbit controls then
  room: (floor: string, id: string) => RoomIn | undefined;
  floor: (floor: string) => FloorIn | undefined; // its openings, stairs and columns
  occluders: () => THREE.Object3D[]; // the floor models that hide what is behind them
  accent: () => string;
  onSelect: (s: Selected | null) => void;
  onMove: (s: Selected, x: number, y: number, rot: number) => void; // a finished drag, plan mm
};

const TAP = 4; // px

export function createPieceEditor(o: Opts) {
  const ray = new THREE.Raycaster();
  let sel: Selected | null = null;
  let ring: THREE.LineLoop | null = null;
  let drag: { id: number; grab: [number, number]; at: [number, number]; rot: number; moved: boolean; x0: number; y0: number; group: THREE.Object3D; plane: THREE.Plane } | null = null;
  let tapOff: { x: number; y: number } | null = null; // pressed on bare space: a tap there clears the selection
  let used = false;

  const ndc = (e: PointerEvent) => {
    const r = o.canvas.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), o.camera());
    return ray.ray;
  };
  const shown = (g: THREE.Object3D | null) => {
    for (; g; g = g.parent) if (!g.visible) return false;
    return true;
  };
  const pieceHit = (r: THREE.Ray): { group: THREE.Object3D; point: THREE.Vector3 } | null => {
    const caster = new THREE.Raycaster(r.origin, r.direction);
    const wall = surfaceDistance(o.occluders(), r);
    for (const h of caster.intersectObjects([...o.groups()], true)) {
      if (h.distance > wall + 0.02) break;
      if (!shown(h.object)) continue;
      let g: THREE.Object3D | null = h.object;
      while (g && !g.userData.piece) g = g.parent;
      if (g) return { group: g, point: h.point };
    }
    return null;
  };
  const floorOf = (g: THREE.Object3D) => (g.parent?.userData.floorId as string | undefined) ?? null;

  const clearRing = () => {
    ring?.removeFromParent();
    ring?.geometry.dispose();
    (ring?.material as THREE.Material | undefined)?.dispose();
    ring = null;
  };
  const mark = (g: THREE.Object3D, p: Piece) => {
    clearRing();
    const [hw, hd] = [p.w / 2000, p.d / 2000];
    ring = new THREE.LineLoop(
      new THREE.BufferGeometry().setFromPoints([[-hw, hd], [hw, hd], [hw, -hd], [-hw, -hd]].map(([x, z]) => new THREE.Vector3(x, 0.02, z))),
      new THREE.LineBasicMaterial({ color: o.accent(), depthTest: false }),
    );
    ring.renderOrder = 2;
    ring.raycast = () => {};
    ring.userData = { gizmo: true };
    g.add(ring);
  };
  const find = (floor: string, id: string) => {
    for (const grp of o.groups()) if (grp.userData.floorId === floor) return grp.children.find((c) => c.userData.pieceId === id) ?? null;
    return null;
  };
  const set = (floor: string, g: THREE.Object3D | null) => {
    const piece = g?.userData.piece as Piece | undefined;
    sel = g && piece ? { floor, piece, room: o.room(floor, piece.room) } : null;
    if (g && sel) mark(g, sel.piece);
    else clearRing();
    o.onSelect(sel);
  };

  const siteFor = (floor: string, but?: string) => {
    const others: Piece[] = [];
    for (const g of o.groups()) if (g.userData.floorId === floor) g.children.forEach((c) => c.userData.pieceId !== but && others.push(c.userData.piece as Piece));
    return siteOf(o.floor(floor), others);
  };
  const stand = (g: THREE.Object3D, x: number, y: number, rot: number) => {
    g.position.x = x / 1000;
    g.position.z = -y / 1000;
    g.rotation.y = rot + Math.PI / 2;
  };
  /** Where a dragged piece goes for the pointer at (x, y), or null to stay at the last clear spot. */
  const dragSpot = (s: Selected, x: number, y: number): Spot | null => {
    const want = { ...s.piece, x, y };
    if (!s.room) return want;
    const site = siteFor(s.floor, s.piece.id);
    if (HUNG.includes(s.piece.kind)) return placeNear(s.room, want, site, s.piece);
    const next = { ...want, ...keepInRoom(s.room, want) };
    return isClear(site, next, s.piece) ? next : null;
  };

  const planAt = (g: THREE.Object3D, r: THREE.Ray, plane: THREE.Plane): [number, number] | null => {
    const w = r.intersectPlane(plane, new THREE.Vector3());
    if (!w || !g.parent) return null;
    const l = g.parent.worldToLocal(w);
    return [l.x * 1000, -l.z * 1000];
  };

  // not `enabled()`: measuring switched on mid-drag must still give the orbit controls back
  const release = () => {
    if (!o.walking()) o.controls.enabled = true;
  };

  const down = (e: PointerEvent) => {
    if (!e.isPrimary || e.button !== 0 || !o.enabled()) return;
    const r = ndc(e);
    const hit = pieceHit(r);
    const floor = hit && floorOf(hit.group);
    if (!hit || !floor) {
      tapOff = sel ? { x: e.clientX, y: e.clientY } : null;
      return;
    }
    if (sel?.piece.id !== (hit.group.userData.piece as Piece).id || sel.floor !== floor) set(floor, hit.group);
    used = true;
    const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), -hit.group.getWorldPosition(new THREE.Vector3()).y);
    const at = planAt(hit.group, r, plane);
    const p = hit.group.userData.piece as Piece;
    if (!at) return;
    o.controls.enabled = false; // before the orbit controls' own pointerdown (this listener is a capture one)
    o.canvas.setPointerCapture?.(e.pointerId);
    drag = { id: e.pointerId, grab: [p.x - at[0], p.y - at[1]], at: [p.x, p.y], rot: p.rot, moved: false, x0: e.clientX, y0: e.clientY, group: hit.group, plane };
  };
  const move = (e: PointerEvent) => {
    if (!drag || e.pointerId !== drag.id) return;
    if (!drag.moved && Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0) <= TAP) return;
    const at = planAt(drag.group, ndc(e), drag.plane);
    const s = sel;
    if (!at || !s) return;
    drag.moved = true;
    const spot = dragSpot(s, at[0] + drag.grab[0], at[1] + drag.grab[1]);
    if (!spot) return;
    drag.at = [spot.x, spot.y];
    drag.rot = spot.rot;
    stand(drag.group, spot.x, spot.y, spot.rot);
  };
  const end = (e: PointerEvent) => {
    if (drag && e.pointerId === drag.id) {
      const d = drag;
      drag = null;
      release();
      o.canvas.releasePointerCapture?.(e.pointerId);
      if (d.moved && sel && e.type === "pointerup") o.onMove(sel, Math.round(d.at[0]), Math.round(d.at[1]), d.rot);
      else if (d.moved && sel) stand(d.group, sel.piece.x, sel.piece.y, sel.piece.rot); // cancelled: back where it was
    }
    if (tapOff && e.type === "pointerup" && Math.hypot(e.clientX - tapOff.x, e.clientY - tapOff.y) <= TAP) set("", null);
    tapOff = null;
  };
  const key = (e: KeyboardEvent) => {
    if (e.key === "Escape" && sel && !(e.target instanceof Element && e.target.closest("input, select, textarea"))) set("", null);
  };

  o.canvas.addEventListener("pointerdown", down, true);
  o.canvas.addEventListener("pointermove", move);
  o.canvas.addEventListener("pointerup", end);
  o.canvas.addEventListener("pointercancel", end);
  window.addEventListener("keydown", key);

  return {
    get selected() { return sel; },
    /** The free spot nearest `at` for a new piece of `kind` in the room, or null when the room has none. */
    place(floor: string, room: RoomIn, kind: Kind, at: Pt): Spot | null {
      const [w, d, h] = SIZES[kind];
      return placeNear(room, { kind, x: at[0], y: at[1], rot: 0, w, d, h }, siteFor(floor));
    },
    /** True once after a gesture that edited: the host's own tap handling must skip that pointer up. */
    consumed: () => (used ? ((used = false), true) : false),
    select(floor: string, id: string | null) {
      const g = id ? find(floor, id) : null;
      set(floor, g);
    },
    /** After the floor's furniture was rebuilt: find the selected piece again (it may be gone). */
    reattach() {
      if (drag && !drag.group.parent?.parent) { // its floor was rebuilt under the finger (a failed save): that drag is over
        o.canvas.releasePointerCapture?.(drag.id);
        drag = null;
        release();
      }
      if (!sel) return;
      const g = find(sel.floor, sel.piece.id);
      const floor = sel.floor;
      set(floor, g);
    },
    dispose() {
      o.canvas.removeEventListener("pointerdown", down, true);
      o.canvas.removeEventListener("pointermove", move);
      o.canvas.removeEventListener("pointerup", end);
      o.canvas.removeEventListener("pointercancel", end);
      window.removeEventListener("keydown", key);
      clearRing();
      if (drag) release();
    },
  };
}
