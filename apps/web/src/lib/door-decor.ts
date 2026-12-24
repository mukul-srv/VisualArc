// How a door looks up close: raised panels and a lever on a leaf, glazed sashes on a wide outside door, a sectional
// front on a garage door. Viewer-only decor hung on the engine's leaf, so it swings, hides and is cut with it; never
// picked, measured, saved or exported. The leaf itself keeps its size; the Accuracy view shows it plain.
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { inside, type Pt, type RoomIn } from "./furnish";
import type { OpeningData } from "./selection";

export type DoorFloor = { rooms: RoomIn[]; walls?: { id: string; thickness?: { value: number } | null }[] };
export type DoorLook = "panel" | "sashes" | "glazed" | "sectional";
const WIDE = 1700; // mm, as the engine's symbol_slider_door_mm: from here on an unhinged door is no single leaf
const GARAGE = /garage|carport|car ?park|parking|гараж/i;

export function doorLook(o: OpeningData, floor: DoorFloor): DoorLook {
  const [a, b] = [o.span.start, o.span.end], len = Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (o.swing || len < WIDE) return "panel";
  const reach = (floor.walls?.find((w) => w.id === o.wall_id)?.thickness?.value ?? 300) / 2 + 150;
  const n: Pt = [(-(b[1] - a[1]) / len) * reach, ((b[0] - a[0]) / len) * reach];
  const sides = [1, -1].map((k): Pt => [(a[0] + b[0]) / 2 + n[0] * k, (a[1] + b[1]) / 2 + n[1] * k]).map((p) => floor.rooms.find((r) => inside(p, r.polygon)));
  if (sides.some((r) => r && GARAGE.test(r.name))) return "sectional";
  return sides.every(Boolean) ? "sashes" : "glazed";
}

type Part = { geos: THREE.BufferGeometry[]; material: () => THREE.Material };

/** Relief for a leaf `L` long, `H` high and `T` thick (m), centred on the origin, length along x. `free`: the side the
 *  lever is on, 0 = hinge unknown, no lever. */
function relief(look: DoorLook, L: number, H: number, T: number, free: number) {
  const wood: THREE.BufferGeometry[] = [], frame: THREE.BufferGeometry[] = [], metal: THREE.BufferGeometry[] = [];
  const box = (into: THREE.BufferGeometry[], x0: number, x1: number, y0: number, y1: number, z0: number, z1: number) =>
    into.push(new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0).translate((x0 + x1) / 2, (y0 + y1) / 2 - H / 2, (z0 + z1) / 2));
  const both = (into: THREE.BufferGeometry[], x0: number, x1: number, y0: number, y1: number, d: number) => {
    box(into, x0, x1, y0, y1, T / 2 - 0.002, T / 2 + d);
    box(into, x0, x1, y0, y1, -T / 2 - d, -T / 2 + 0.002);
  };
  const field = (x0: number, x1: number, y0: number, y1: number) => { // a moulding round a raised field
    const w = 0.022, i = 0.055;
    if (x1 - x0 < 4 * i || y1 - y0 < 4 * i) return;
    both(wood, x0, x1, y0, y0 + w, 0.01);
    both(wood, x0, x1, y1 - w, y1, 0.01);
    both(wood, x0, x0 + w, y0 + w, y1 - w, 0.01);
    both(wood, x1 - w, x1, y0 + w, y1 - w, 0.01);
    both(wood, x0 + i, x1 - i, y0 + i, y1 - i, 0.006);
  };
  if (look === "panel" || look === "sashes") {
    const n = look === "panel" ? 1 : Math.max(2, Math.round(L / 1.0)), w = L / n, stile = Math.min(0.11, w * 0.16);
    for (let k = 0; k < n; k++) {
      const x = -L / 2 + k * w;
      field(x + stile, x + w - stile, 0.2, 0.88);
      field(x + stile, x + w - stile, 1.06, H - 0.13);
      if (k) both(frame, x - 0.006, x + 0.006, 0, H, 0.004); // where two sashes meet
    }
  } else if (look === "sectional") {
    const rows = Math.max(3, Math.round(H / 0.5)), cols = Math.max(2, Math.round(L / 0.7)), h = H / rows, w = L / cols;
    for (let r = 0; r < rows; r++) {
      if (r) both(frame, -L / 2, L / 2, r * h - 0.006, r * h + 0.006, 0.003);
      for (let c = 0; c < cols; c++) both(wood, -L / 2 + c * w + 0.06, -L / 2 + (c + 1) * w - 0.06, r * h + 0.07, (r + 1) * h - 0.07, 0.012);
    }
  } else {
    const n = Math.max(2, Math.round(L / 1.1)), w = L / n, s = 0.03;
    both(frame, -L / 2, L / 2, 0, 0.09, 0.012);
    both(frame, -L / 2, L / 2, H - 0.07, H, 0.012);
    for (let k = 0; k <= n; k++) {
      const x = Math.min(L / 2 - s, Math.max(-L / 2 + s, -L / 2 + k * w));
      both(frame, x - s, x + s, 0.09, H - 0.07, 0.012);
    }
    const grip = -L / 2 + Math.floor(n / 2) * w - 0.012;
    both(metal, grip, grip + 0.024, 0.85, 1.2, 0.045);
  }
  if (look === "panel" && free && L > 0.4) {
    const x = free * (L / 2 - 0.06), y = 1.02 - H / 2;
    for (const z of [1, -1]) {
      metal.push(new THREE.CylinderGeometry(0.026, 0.026, 0.01, 24).rotateX(Math.PI / 2).translate(x, y, z * (T / 2 + 0.005)));
      metal.push(new THREE.CylinderGeometry(0.009, 0.009, 0.05, 12).rotateX(Math.PI / 2).translate(x, y, z * (T / 2 + 0.03)));
      metal.push(new THREE.CapsuleGeometry(0.009, 0.11, 6, 12).rotateZ(Math.PI / 2).translate(x - free * 0.05, y, z * (T / 2 + 0.052)));
    }
  }
  return { wood, frame, metal };
}

const each = (root: THREE.Object3D, part: string) => {
  const out: THREE.Mesh[] = [];
  root.traverse((o) => {
    if ((o as THREE.Mesh).isMesh && o.userData.type === "opening_part" && o.userData.part === part) out.push(o as THREE.Mesh);
  });
  return out;
};

/** Dress every door leaf of a loaded floor (once; a second call does nothing). */
export function dressDoors(root: THREE.Object3D, floor: DoorFloor): void {
  const glass = each(root, "glass")[0]?.material as THREE.Material | undefined;
  const frames = new Map(each(root, "frame").map((m) => [(m.userData.opening as OpeningData | undefined)?.id, m.material as THREE.MeshStandardMaterial]));
  for (const leaf of each(root, "leaf")) {
    const o = leaf.userData.opening as OpeningData | undefined;
    const pos = leaf.geometry.getAttribute("position");
    if (!o || !pos || leaf.userData.dressed) continue;
    // the leaf's own frame, read off its mesh: x along the opening (plan y is three -z), z through the leaf
    const dx = o.span.end[0] - o.span.start[0], dz = -(o.span.end[1] - o.span.start[1]), len = Math.hypot(dx, dz);
    if (!(len > 0)) continue;
    const axes = new THREE.Matrix4().makeRotationY(Math.atan2(-dz, dx));
    const back = axes.clone().invert(), box = new THREE.Box3(), v = new THREE.Vector3();
    for (let i = 0; i < pos.count; i++) box.expandByPoint(v.fromBufferAttribute(pos, i).applyMatrix4(back));
    const size = box.getSize(new THREE.Vector3()), mid = box.getCenter(new THREE.Vector3());
    if (size.y < 1.5 || size.z > 0.2 || size.x < 0.3) continue; // no ordinary leaf
    let free = 0;
    if (o.swing) { // the leaf hangs on a pivot at its hinge (see buildDoors)
      leaf.updateMatrix();
      free = v.set(0, 0, 0).applyMatrix4(leaf.matrix.clone().invert()).applyMatrix4(back).x > mid.x ? -1 : 1;
    }
    const look = doorLook(o, floor), { wood, frame, metal } = relief(look, size.x, size.y, size.z, free);
    const own = leaf.material as THREE.MeshStandardMaterial, dark = frames.get(o.id)?.color ?? own.color.clone().multiplyScalar(0.6);
    const parts: (Part & { follows?: boolean })[] = [
      { geos: wood, material: () => own, follows: true },
      { geos: frame, material: () => new THREE.MeshStandardMaterial({ color: dark, roughness: 0.6 }) },
      { geos: metal, material: () => new THREE.MeshStandardMaterial({ color: "#c3beb4", roughness: 0.35, metalness: 0.3 }) },
    ];
    for (const { geos, material, follows } of parts) {
      if (!geos.length) continue;
      const flat = geos.map((g) => (g.index ? g.toNonIndexed() : g));
      const geo = mergeGeometries(flat), uv = geo.getAttribute("uv"), at = geo.getAttribute("position");
      for (let i = 0; i < uv.count; i++) uv.setXY(i, at.getX(i), at.getY(i)); // metres, as the library's tiles
      const mesh = new THREE.Mesh(geo.translate(mid.x, mid.y, mid.z).applyMatrix4(axes), material());
      [...geos, ...flat].forEach((g) => g.dispose());
      mesh.userData = { decor: true, cut: true, doorLook: true, follows };
      mesh.castShadow = mesh.receiveShadow = true;
      mesh.raycast = () => {};
      leaf.add(mesh);
    }
    leaf.userData.dressed = true;
    if (look === "glazed") {
      leaf.userData.plain = leaf.userData.originalMaterial ?? own;
      leaf.userData.glazed = glass?.clone() ?? new THREE.MeshStandardMaterial({ color: "#9fd0e6", roughness: 0.1, transparent: true, opacity: 0.35 });
    }
  }
}

/** Show the doors dressed, or plain as the model has them. A material the user chose for a leaf always stays. */
export function setDoorLook(root: THREE.Object3D, on: boolean): void {
  for (const leaf of each(root, "leaf")) {
    if (!leaf.userData.dressed) continue;
    leaf.children.forEach((c) => {
      if (!c.userData.doorLook) return;
      c.visible = on;
      if (c.userData.follows) (c as THREE.Mesh).material = leaf.material; // the user may have picked another one
    });
    const { plain, glazed } = leaf.userData;
    if (glazed && (leaf.material === plain || leaf.material === glazed)) {
      leaf.material = on ? glazed : plain;
      leaf.castShadow = !on;
    } else if (glazed) leaf.castShadow = true; // the user's own material: a solid door again
  }
}
