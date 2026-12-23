import * as THREE from "three";

// Viewer-only depth cues derived from the loaded meshes: edge lines and soft contact shading baked once
// into a small canvas (no per-frame pass). Nothing here is pickable, measured or exported.

/** Outlines are for looking at the model; a walking camera leaves them out, a real room has no ink lines. */
export const OUTLINE_LAYER = 2;

const SOLID = ["wall", "junction"];
const meshesOf = (root: THREE.Object3D, types: string[]) => {
  const out: THREE.Mesh[] = [];
  root.traverse((o) => {
    if ((o as THREE.Mesh).isMesh && types.includes(o.userData?.type)) out.push(o as THREE.Mesh);
  });
  return out;
};

function decor<T extends THREE.Object3D>(o: T): T {
  o.userData.decor = o.userData.relief = true;
  o.raycast = () => {};
  return o;
}

const lines = (points: ArrayLike<number>) => {
  const l = decor(new THREE.LineSegments(
    new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(points as number[], 3)),
    new THREE.LineBasicMaterial({ color: 0x3a2f26, transparent: true, opacity: 0.4 }),
  ));
  l.layers.set(OUTLINE_LAYER);
  return l;
};

/** Outline walls, roofs and openings. An edge shared by exactly two wall pieces is a seam in a continuous face and is left out. */
export function addEdges(root: THREE.Object3D): void {
  root.updateWorldMatrix(true, true);
  const toRoot = root.matrixWorld.clone().invert();
  const seen = new Map<string, { n: number; seg: number[] }>();
  for (const m of meshesOf(root, SOLID)) {
    const p = new THREE.EdgesGeometry(m.geometry, 25).applyMatrix4(toRoot.clone().multiply(m.matrixWorld)).getAttribute("position");
    for (let i = 0; i < p.count; i += 2) {
      const a = [p.getX(i), p.getY(i), p.getZ(i)], b = [p.getX(i + 1), p.getY(i + 1), p.getZ(i + 1)];
      const key = [a, b].map((v) => v.map((x) => Math.round(x * 1000)).join()).sort((p, q) => p.localeCompare(q)).join("|");
      const got = seen.get(key);
      if (got) got.n++;
      else seen.set(key, { n: 1, seg: [...a, ...b] });
    }
  }
  const kept = [...seen.values()].filter((e) => e.n !== 2).flatMap((e) => e.seg);
  if (kept.length) root.add(lines(kept));
  // children of their own mesh, so they swing with a door and hide with the roof
  for (const m of meshesOf(root, ["opening_part", "roof"]))
    m.add(lines(new THREE.EdgesGeometry(m.geometry, 25).getAttribute("position").array));
}

type Tri = [number, number][];

/** Plan (x, z) triangles of the meshes, all wound the same way so one fill never cancels itself. */
export function footprint(meshes: THREE.Mesh[]): Tri[] {
  const out: Tri[] = [];
  const v = new THREE.Vector3();
  for (const m of meshes) {
    m.updateWorldMatrix(true, false);
    const p = m.geometry.getAttribute("position"), idx = m.geometry.getIndex();
    const n = idx ? idx.count : p.count;
    for (let i = 0; i < n; i += 3) {
      const t = [0, 1, 2].map((k): [number, number] => {
        v.fromBufferAttribute(p, idx ? idx.getX(i + k) : i + k).applyMatrix4(m.matrixWorld);
        return [v.x, v.z];
      });
      const area = (t[1][0] - t[0][0]) * (t[2][1] - t[0][1]) - (t[2][0] - t[0][0]) * (t[1][1] - t[0][1]);
      if (Math.abs(area) > 1e-8) out.push(area < 0 ? [t[0], t[2], t[1]] : t); // vertical faces have no plan area
    }
  }
  return out;
}

/** A flat plane at height `y` carrying the blurred footprint of `cast`, optionally clipped to `clip`'s footprint. */
export function contactShade(cast: THREE.Mesh[], y: number, blur: number, opacity: number, clip?: THREE.Mesh[]): THREE.Mesh | null {
  const tris = footprint(cast);
  if (!tris.length) return null;
  const box = new THREE.Box2().setFromPoints(tris.flat().map(([x, z]) => new THREE.Vector2(x, z))).expandByScalar(blur * 2);
  const size = box.getSize(new THREE.Vector2());
  const scale = Math.min(64, 1024 / Math.max(size.x, size.y)); // px per metre
  const canvas = document.createElement("canvas");
  canvas.width = Math.ceil(size.x * scale);
  canvas.height = Math.ceil(size.y * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const path = (list: Tri[], shift: number) => {
    ctx.beginPath();
    for (const t of list) {
      t.forEach(([x, z], i) => ctx[i ? "lineTo" : "moveTo"]((x - box.min.x) * scale + shift, (z - box.min.y) * scale));
      ctx.closePath();
    }
  };
  if (clip) {
    path(footprint(clip), 0);
    ctx.clip();
  }
  // the shape is drawn off the canvas and only its blurred shadow lands on it (works without ctx.filter)
  ctx.shadowColor = "#000";
  ctx.shadowBlur = blur * scale;
  ctx.shadowOffsetX = canvas.width * 2;
  path(tris, -canvas.width * 2);
  ctx.fill();
  const plane = decor(new THREE.Mesh(
    new THREE.PlaneGeometry(canvas.width / scale, canvas.height / scale).rotateX(-Math.PI / 2),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(canvas), transparent: true, opacity, depthWrite: false, toneMapped: false }),
  ));
  plane.position.set(box.min.x + canvas.width / scale / 2, y, box.min.y + canvas.height / scale / 2);
  return plane;
}

/** Edges and room-corner shading for each floor, plus one contact shadow on the ground under the lowest.
 *  Call once per load, while the floor roots still sit at the origin. */
export function addRelief(roots: THREE.Object3D[]): void {
  const base = (r: THREE.Object3D) => new THREE.Box3().setFromObject(r).min.y;
  const lowest = [...roots].sort((a, b) => base(a) - base(b))[0];
  const under = lowest && contactShade(meshesOf(lowest, [...SOLID, "slab", "floor_boundary"]), base(lowest) - 0.003, 0.9, 0.38);
  for (const root of roots) {
    const floors = meshesOf(root, ["floor_boundary"]);
    const walls = meshesOf(root, SOLID);
    addEdges(root);
    if (floors.length && walls.length) {
      const top = Math.max(...floors.map((m) => new THREE.Box3().setFromObject(m).max.y));
      const corner = contactShade(walls, top + 0.004, 0.35, 0.35, floors);
      if (corner) root.add(corner);
    }
  }
  if (under) lowest.add(under);
}

export function setReliefVisible(root: THREE.Object3D, on: boolean): void {
  root.traverse((o) => {
    if (o.userData.relief) o.visible = on; // only its own: furniture, finishes and cut lids are decor too
  });
}
