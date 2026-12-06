import * as THREE from "three";
import { furnish, type FloorIn, type Piece } from "./furnish";
import { chooseModel, cloneModel, loadIndex, Models, propsFor, type Entry } from "./furniture-models";

// Parametric furniture from boxes and cylinders: each piece is built to its own width, so it fits the wall exactly.
// Local frame: x = width, z = front (the side a person faces), y = up. Metres.
const PAL = {
  oak: "#b9895c", walnut: "#6e4c36", oat: "#cdbfa6", clay: "#a65c42", graphite: "#383b40", white: "#f0eee8",
  steel: "#b8bbc0", stone: "#d9d3c7", leaf: "#5f7d54", black: "#1d1f22", glass: "#aac4cc", rug: "#d9cfbf", lamp: "#f3e3c3",
};
// caches live for one buildFurniture call: the group owns its geometries and materials (see disposeFurniture)
let mats = new Map<string, THREE.MeshStandardMaterial>();
function mat(color: string, rough = 0.85, metal = 0): THREE.MeshStandardMaterial {
  const k = `${color}/${rough}/${metal}`;
  let m = mats.get(k);
  if (!m) mats.set(k, (m = new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal })));
  return m;
}
type G = THREE.Group;
function box(g: G, w: number, h: number, d: number, x: number, y: number, z: number, color: string, rough = 0.85, bevel = true): void {
  const geo = bevel && Math.min(w, h, d) > 0.03 ? roundBox(w, h, d, Math.min(0.025, Math.min(w, h, d) / 4)) : new THREE.BoxGeometry(w, h, d);
  const m = new THREE.Mesh(geo, mat(color, rough));
  m.position.set(x, y + h / 2, z);
  m.castShadow = m.receiveShadow = true;
  g.add(m);
}
let rbCache = new Map<string, THREE.BufferGeometry>();
function roundBox(w: number, h: number, d: number, r: number): THREE.BufferGeometry {
  const k = [w, h, d, r].map((n) => n.toFixed(3)).join("/");
  let geo = rbCache.get(k);
  if (!geo) {
    // a box with its edges pulled in: cheap soft edge without an extra dependency
    geo = new THREE.BoxGeometry(w, h, d, 3, 3, 3);
    const p = geo.attributes.position;
    const v = new THREE.Vector3();
    for (let i = 0; i < p.count; i++) {
      v.fromBufferAttribute(p, i);
      const q = new THREE.Vector3(Math.max(-w / 2 + r, Math.min(w / 2 - r, v.x)), Math.max(-h / 2 + r, Math.min(h / 2 - r, v.y)), Math.max(-d / 2 + r, Math.min(d / 2 - r, v.z)));
      const dir = v.clone().sub(q);
      if (dir.lengthSq() > 1e-12) v.copy(q).add(dir.setLength(r));
      p.setXYZ(i, v.x, v.y, v.z);
    }
    geo.computeVertexNormals();
    rbCache.set(k, geo);
  }
  return geo;
}
function cyl(g: G, r1: number, r2: number, h: number, x: number, y: number, z: number, color: string, rough = 0.8): void {
  const m = new THREE.Mesh(new THREE.CylinderGeometry(r2, r1, h, 20), mat(color, rough));
  m.position.set(x, y + h / 2, z);
  m.castShadow = m.receiveShadow = true;
  g.add(m);
}
function ball(g: G, r: number, x: number, y: number, z: number, color: string): void {
  const m = new THREE.Mesh(new THREE.IcosahedronGeometry(r, 2), mat(color, 0.9));
  m.position.set(x, y, z);
  m.castShadow = true;
  g.add(m);
}

type Build = (g: G, w: number, d: number, h: number) => void;
const legs = (g: G, w: number, d: number, h: number, color: string, t = 0.04) => {
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) box(g, t, h, t, sx * (w / 2 - t), 0, sz * (d / 2 - t), color, 0.6, false);
};
const BUILD: Record<Piece["kind"], Build> = {
  sofa(g, w, d, h) {
    const arm = 0.16;
    box(g, w, 0.22, d, 0, 0.08, 0, PAL.oat); // seat base
    box(g, w, h - 0.08, 0.2, 0, 0.08, -d / 2 + 0.1, PAL.oat); // back
    for (const s of [-1, 1]) box(g, arm, 0.5, d, s * (w / 2 - arm / 2), 0.08, 0, PAL.oat); // arms
    const n = w > 2.4 ? 3 : 2;
    for (let i = 0; i < n; i++) box(g, (w - 2 * arm - 0.04) / n - 0.02, 0.14, d - 0.3, -((w - 2 * arm) / 2) + ((i + 0.5) * (w - 2 * arm)) / n, 0.3, 0.08, PAL.oat, 0.95);
    legs(g, w - 0.1, d - 0.1, 0.08, PAL.walnut, 0.05);
  },
  armchair(g, w, d, h) {
    box(g, w, 0.2, d, 0, 0.1, 0, PAL.clay);
    box(g, w, h - 0.1, 0.16, 0, 0.1, -d / 2 + 0.08, PAL.clay);
    for (const s of [-1, 1]) box(g, 0.12, 0.4, d, s * (w / 2 - 0.06), 0.1, 0, PAL.clay);
    box(g, w - 0.3, 0.1, d - 0.3, 0, 0.3, 0.06, PAL.clay, 0.95);
    legs(g, w - 0.1, d - 0.1, 0.1, PAL.walnut, 0.04);
  },
  "coffee-table"(g, w, d, h) {
    box(g, w, 0.04, d, 0, h - 0.04, 0, PAL.oak, 0.5);
    legs(g, w - 0.05, d - 0.05, h - 0.04, PAL.walnut, 0.04);
  },
  "tv-unit"(g, w, d, h) {
    box(g, w, h - 0.1, d, 0, 0.1, 0, PAL.walnut, 0.6);
    legs(g, w - 0.1, d - 0.05, 0.1, PAL.black, 0.03);
    box(g, w * 0.55, 0.65, 0.04, 0, h, -d * 0.1, PAL.black, 0.3); // screen
  },
  rug(g, w, d) {
    box(g, w, 0.012, d, 0, 0.002, 0, PAL.rug, 1, false);
  },
  plant(g, w, d, h) {
    cyl(g, 0.15, 0.2, 0.32, 0, 0, 0, PAL.clay);
    cyl(g, 0.02, 0.02, h * 0.4, 0, 0.3, 0, PAL.leaf);
    for (const [x, y, z, r] of [[0, h * 0.62, 0, 0.26], [0.1, h * 0.78, 0.06, 0.2], [-0.12, h * 0.52, -0.05, 0.18], [0.02, h * 0.9, -0.04, 0.14]]) ball(g, r, x, y, z, PAL.leaf);
    void w; void d;
  },
  "floor-lamp"(g, w, d, h) {
    cyl(g, 0.12, 0.12, 0.02, 0, 0, 0, PAL.black);
    cyl(g, 0.01, 0.01, h - 0.3, 0, 0.02, 0, PAL.black);
    cyl(g, 0.17, 0.12, 0.3, 0, h - 0.3, 0, PAL.lamp, 0.9);
    void w; void d;
  },
  bed(g, w, d, h) {
    box(g, w, 0.22, d, 0, 0.1, 0, PAL.walnut, 0.6); // frame
    box(g, w - 0.06, 0.22, d - 0.12, 0, 0.3, 0.03, PAL.white, 0.95); // mattress
    box(g, w + 0.06, 0.95, 0.08, 0, 0.1, -d / 2 + 0.04, PAL.oat, 0.9); // headboard
    for (const s of [-1, 1]) box(g, w / 2 - 0.2, 0.12, 0.38, s * (w / 4), 0.52, -d / 2 + 0.34, PAL.white, 0.95);
    box(g, w - 0.06, 0.04, d * 0.55, 0, 0.5, d * 0.18, PAL.clay, 0.95, false); // runner
    legs(g, w - 0.1, d - 0.1, 0.1, PAL.black, 0.05);
    void h;
  },
  bedside(g, w, d, h) {
    box(g, w, h - 0.1, d, 0, 0.1, 0, PAL.oak, 0.6);
    box(g, w - 0.06, 0.02, 0.01, 0, h * 0.6, d / 2 + 0.002, PAL.black, 0.5, false);
    legs(g, w - 0.05, d - 0.05, 0.1, PAL.black, 0.03);
  },
  wardrobe(g, w, d, h) {
    box(g, w, h - 0.08, d, 0, 0.08, 0, PAL.stone, 0.7);
    const n = Math.max(2, Math.round(w / 0.6));
    for (let i = 1; i < n; i++) box(g, 0.006, h - 0.2, 0.008, -w / 2 + (i * w) / n, 0.14, d / 2 + 0.002, PAL.graphite, 0.5, false);
    for (let i = 0; i < n; i += 2) box(g, 0.012, 0.3, 0.02, -w / 2 + ((i + 1) * w) / n - 0.06, 1.0, d / 2 + 0.01, PAL.black, 0.4, false);
    box(g, w - 0.04, 0.08, d - 0.04, 0, 0, 0, PAL.black, 0.8, false);
  },
  counter(g, w, d, h) {
    box(g, w - 0.01, h - 0.04 - 0.1, d - 0.03, 0, 0.1, -0.015, PAL.stone, 0.6);
    box(g, w, 0.04, d, 0, h - 0.04, 0, PAL.graphite, 0.35); // worktop
    box(g, w - 0.01, 0.1, d - 0.08, 0, 0, -0.04, PAL.black, 0.8, false); // plinth
    const n = Math.max(2, Math.round(w / 0.6));
    for (let i = 1; i < n; i++) box(g, 0.005, h - 0.2, 0.006, -w / 2 + (i * w) / n, 0.12, d / 2 - 0.012, PAL.graphite, 0.5, false);
  },
  "wall-cabinet"(g, w, d, h) {
    box(g, w, h, d, 0, 1.4, 0, PAL.stone, 0.6);
    const n = Math.max(2, Math.round(w / 0.6));
    for (let i = 1; i < n; i++) box(g, 0.005, h - 0.1, 0.006, -w / 2 + (i * w) / n, 1.45, d / 2 + 0.002, PAL.graphite, 0.5, false);
  },
  fridge(g, w, d, h) {
    box(g, w - 0.02, h, d - 0.04, 0, 0, 0, PAL.steel, 0.35);
    box(g, 0.02, 0.5, 0.03, w / 2 - 0.1, h * 0.55, d / 2 - 0.01, PAL.graphite, 0.4, false);
  },
  "dining-table"(g, w, d, h) {
    box(g, w, 0.04, d, 0, h - 0.04, 0, PAL.oak, 0.5);
    legs(g, w - 0.1, d - 0.1, h - 0.04, PAL.walnut, 0.06);
  },
  chair(g, w, d, h) {
    box(g, w, 0.05, d, 0, 0.44, 0, PAL.clay, 0.8);
    box(g, w, h - 0.49, 0.04, 0, 0.49, -d / 2 + 0.02, PAL.clay, 0.8);
    legs(g, w - 0.04, d - 0.04, 0.44, PAL.black, 0.03);
  },
  sideboard(g, w, d, h) {
    box(g, w, h - 0.12, d, 0, 0.12, 0, PAL.oak, 0.6);
    legs(g, w - 0.1, d - 0.05, 0.12, PAL.black, 0.03);
    for (let i = 1; i < 3; i++) box(g, 0.005, h - 0.25, 0.006, -w / 2 + (i * w) / 3, 0.18, d / 2 + 0.002, PAL.graphite, 0.5, false);
  },
  toilet(g, w, d, h) {
    box(g, w * 0.9, 0.2, 0.18, 0, 0.55, -d / 2 + 0.09, PAL.white, 0.25); // cistern
    box(g, w * 0.7, 0.4, d * 0.65, 0, 0, -d / 2 + 0.2 + d * 0.325 - 0.1, PAL.white, 0.25);
    void h;
  },
  vanity(g, w, d, h) {
    box(g, w, h - 0.12, d, 0, 0, 0, PAL.white, 0.5);
    box(g, w * 0.7, 0.02, d * 0.75, 0, h - 0.12, 0.02, PAL.stone, 0.3, false);
    box(g, w * 0.8, 0.8, 0.02, 0, 1.1, -d / 2 + 0.01, PAL.glass, 0.1, false); // mirror
  },
  shower(g, w, d) {
    box(g, w, 0.04, d, 0, 0, 0, PAL.stone, 0.5, false);
    const m = new THREE.MeshStandardMaterial({ color: PAL.glass, transparent: true, opacity: 0.28, roughness: 0.1 });
    for (const [pw, pd, x, z] of [[w, 0.01, 0, d / 2], [0.01, d, w / 2, 0]] as const) {
      const p = new THREE.Mesh(new THREE.BoxGeometry(pw, 2, pd), m);
      p.position.set(x, 1, z);
      g.add(p);
    }
  },
  desk(g, w, d, h) {
    box(g, w, 0.035, d, 0, h - 0.035, 0, PAL.oak, 0.5);
    for (const s of [-1, 1]) box(g, 0.04, h - 0.035, d - 0.06, s * (w / 2 - 0.05), 0, 0, PAL.walnut, 0.6);
  },
  bookcase(g, w, d, h) {
    box(g, w, h, d, 0, 0, 0, PAL.walnut, 0.7);
    for (let i = 0; i < 5; i++) box(g, w - 0.08, 0.03, d - 0.02, 0, 0.3 + i * 0.36, 0.02, PAL.oak, 0.6, false);
    for (let i = 0; i < 4; i++) box(g, (w - 0.1) * 0.8, 0.26, d * 0.6, 0, 0.34 + i * 0.36 + 0.01, 0.03, [PAL.clay, PAL.oat, PAL.leaf, PAL.graphite][i], 0.9, false);
  },
  console(g, w, d, h) {
    box(g, w, 0.04, d, 0, h - 0.04, 0, PAL.oak, 0.5);
    legs(g, w - 0.06, d - 0.04, h - 0.04, PAL.black, 0.03);
  },
};

/** One piece in the viewer's frame: plan mm to metres, plan (x, y) to three (x, -y). `y0` is the finished floor. */
export function buildPiece(p: Piece, y0: number): G {
  const g = new THREE.Group();
  BUILD[p.kind](g, p.w / 1000, p.d / 1000, p.h / 1000);
  g.position.set(p.x / 1000, y0, -p.y / 1000);
  g.rotation.y = p.rot + Math.PI / 2; // local +z (the front) to the plan direction `rot`
  g.userData = { decor: true, furniture: true, pieceId: p.id, kind: p.kind, source: p.source, room: p.room };
  g.traverse((o) => {
    o.userData.decor = true;
  });
  return g;
}

type Caches = { mats: Map<string, THREE.MeshStandardMaterial>; geos: Map<string, THREE.BufferGeometry> };
/** Remove a parametric piece's parts. Cached geometry and materials are shared by the group's other pieces: they are freed with the group. Anything else belongs to this piece. */
function clearParts(g: G, keep: Caches): void {
  const kg = new Set(keep.geos.values()), km = new Set(keep.mats.values());
  for (const c of [...g.children]) {
    c.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh) return;
      if (!kg.has(m.geometry)) m.geometry.dispose();
      for (const x of [m.material].flat()) if (!km.has(x as THREE.MeshStandardMaterial)) x.dispose();
    });
    g.remove(c);
  }
}

/** Swap parametric pieces for scanned models where one fits, and set small props on tables. Any miss leaves the parametric piece. */
export async function upgradePieces(pairs: [Piece, G][], index: readonly Entry[] | null, models: Models, keep: Caches = { mats, geos: rbCache }): Promise<void> {
  if (!index || models.dead) return;
  await Promise.all(
    pairs.map(async ([p, g]) => {
      const size = { w: p.w / 1000, d: p.d / 1000, h: p.h / 1000 };
      let top = size.h;
      const pick = chooseModel(index, p.kind, p.id, size);
      const tpl = pick ? await models.get(pick.entry.file) : null;
      if (models.dead) return;
      if (pick && tpl) {
        clearParts(g, keep);
        g.add(cloneModel(tpl, pick.fit));
        top = pick.entry.h * pick.fit.sy;
        if (p.kind === "tv-unit") box(g, size.w * 0.55, 0.65, 0.04, 0, top, -size.d * 0.1, PAL.black, 0.3); // screen, as on the parametric unit
      }
      for (const pr of p.kind === "tv-unit" ? [] : propsFor(p.kind, p.id, size.w, size.d, index)) {
        const t = await models.get(pr.entry.file);
        if (models.dead) return;
        if (!t) continue;
        const o = cloneModel(t, { sx: pr.scale, sy: pr.scale, sz: pr.scale });
        o.position.set(pr.x, top, 0);
        g.add(o);
      }
    }),
  );
}

/** All furniture for a floor as one group; add it to the floor's root so offsets and ghosting follow. Scanned models arrive later and replace the boxes. */
export function buildFurniture(floor: FloorIn, y0: number, onUpgraded?: () => void): { group: G; count: number; skipped: ReturnType<typeof furnish>["skipped"] } {
  const { pieces, skipped } = furnish(floor);
  mats = new Map();
  rbCache = new Map();
  const group = new THREE.Group();
  group.name = "staged-furniture";
  group.userData = { decor: true, furniture: true };
  const caches: Caches = { mats, geos: rbCache };
  group.userData.caches = caches;
  const pairs: [Piece, G][] = pieces.map((p) => [p, buildPiece(p, y0)]);
  pairs.forEach(([, g]) => group.add(g));
  if (pairs.length && typeof document !== "undefined") {
    const models = new Models();
    group.userData.models = models;
    loadIndex().then((index) => upgradePieces(pairs, index, models, caches))
      .then(() => (models.dead ? undefined : onUpgraded?.())) // new meshes need the ghost state and finishes pass
      .catch(() => {}); // silent: the boxes stay
  }
  return { group, count: pieces.length, skipped };
}

/** Free what a furniture group owns (geometries, materials, loaded models); call when its model goes away. */
export function disposeFurniture(group: THREE.Object3D): void {
  (group.userData.models as Models | undefined)?.dispose();
  group.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    if (!m.userData.sharedGeometry) m.geometry.dispose(); // scanned geometry belongs to the group's Models
    [m.material].flat().forEach((x) => x.dispose());
  });
  group.removeFromParent();
}

/** Top of the finished floor in a freshly loaded floor root (call while it sits at the origin). */
export function floorTop(root: THREE.Object3D): number {
  let top = 0;
  const box = new THREE.Box3();
  root.updateWorldMatrix(true, true);
  root.traverse((o) => {
    if ((o as THREE.Mesh).isMesh && o.userData?.type === "floor_boundary") top = Math.max(top, box.setFromObject(o).max.y);
  });
  return top;
}
