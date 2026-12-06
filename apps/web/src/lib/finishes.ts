// Staged default finishes: used only where the user made no choice, never saved, switched with the furniture.
// Floors: the engine's floor mesh is one piece per floor, so per-room floors are thin decals laid on the
// room polygons (viewer-only, not pickable); walls get plaster through the normal material path.
import * as THREE from "three";
import { roomTypes, type FloorIn, type RoomType } from "./furnish";
import { LIBRARY, materialKey, type MaterialDef, type MaterialMap } from "./material-library";
import type { TextureCache } from "./materials";

export const WALL_DEFAULT = "plaster";
const FLOOR: Record<RoomType, string> = { living: "wood-floor", dining: "wood-floor", bedroom: "wood-floor", hall: "wood-floor", study: "wood-floor", kitchen: "tile", bath: "tile" };

/** Library id for a room's own label (null: the name says nothing, the floor is left as it is). */
export const floorFinish = (name: string): string | null => {
  const t = roomTypes(name)[0];
  return t ? FLOOR[t] : null;
};

const ofType = (root: THREE.Object3D, type: string) => {
  const out: THREE.Mesh[] = [];
  root.traverse((o) => (o as THREE.Mesh).isMesh && o.userData?.type === type && o.userData.id && out.push(o as THREE.Mesh));
  return out;
};

/** Plaster for every wall the user left alone; a user's own entry is never overridden. */
export function defaultMaterials(root: THREE.Object3D, floorId: string, user: MaterialMap): MaterialMap {
  const out: MaterialMap = {};
  for (const w of ofType(root, "wall")) {
    const k = materialKey(floorId, w.userData.id);
    if (!user[k]) out[k] = WALL_DEFAULT;
  }
  return { ...out, ...user };
}

/** True when the user chose a material for this floor's own floor mesh: the room decals then stay off. */
export const userChoseFloor = (root: THREE.Object3D, floorId: string, user: MaterialMap) =>
  ofType(root, "floor_boundary").some((m) => !!user[materialKey(floorId, m.userData.id)]);

/** One decal per named room, grouped by finish. `y0` is the finished floor; textures come from the shared cache. */
export function buildFloorFinishes(floor: FloorIn, y0: number, textures: (def: MaterialDef) => Partial<THREE.MeshStandardMaterialParameters>): { group: THREE.Group; count: number } {
  const group = new THREE.Group();
  group.name = "staged-finishes";
  group.userData = { decor: true, finishes: true };
  const mats = new Map<string, THREE.MeshStandardMaterial>(); // one per finish and floor: ghosting edits its material
  for (const r of floor.rooms) {
    const id = floorFinish(r.name);
    const def = LIBRARY.find((m) => m.id === id);
    if (!def || r.polygon.length < 3) continue;
    const ring = (p: [number, number][]) => p.map(([x, y]) => new THREE.Vector2(x / 1000, y / 1000));
    const shape = new THREE.Shape(ring(r.polygon));
    shape.holes = (r.holes ?? []).map((h) => new THREE.Path(ring(h)));
    const geo = new THREE.ShapeGeometry(shape);
    geo.rotateX(-Math.PI / 2); // plan (x, y) to three (x, -y); UVs stay in metres like the engine's
    let mat = mats.get(def.id);
    if (!mat) mats.set(def.id, (mat = new THREE.MeshStandardMaterial({ roughness: 1, ...textures(def), polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 })));
    const m = new THREE.Mesh(geo, mat);
    m.position.y = y0 + 0.002;
    m.receiveShadow = true;
    m.userData = { decor: true, room: r.id };
    m.raycast = () => {};
    group.add(m);
  }
  return { group, count: group.children.length };
}

/** Joints of a warm stone tile, drawn small: the library's tile set is a loud black and beige checker. */
function travertine(): THREE.Texture {
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const g = c.getContext("2d")!;
  g.fillStyle = "#d9cdb7";
  g.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) { // each tile a touch different, as cut stone is
    g.fillStyle = `rgba(${150 + ((i * 7 + j * 13) % 5) * 6}, ${130 + ((i * 3 + j * 5) % 4) * 6}, 100, 0.08)`;
    g.fillRect(i * 64, j * 64, 64, 64);
  }
  g.strokeStyle = "#b8a98f";
  g.lineWidth = 3;
  for (let k = 0; k <= 256; k += 64) {
    g.beginPath(); g.moveTo(k, 0); g.lineTo(k, 256); g.moveTo(0, k); g.lineTo(256, k); g.stroke();
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  t.repeat.set(1 / 1.2, 1 / 1.2); // four 30 cm tiles per 1.2 m
  return t;
}

/** The staged look of a floor finish: pale travertine for tile, the library oak brightened toward a warm
 *  oak for wood (its own set is a dark burnt pine). Textures made here go in `store`, freed by the caller. */
export function stagedLook(def: MaterialDef, cache: TextureCache, store: Map<string, THREE.Texture>): Partial<THREE.MeshStandardMaterialParameters> {
  if (def.id === "tile") {
    let t = store.get("tile");
    if (!t) store.set("tile", (t = travertine()));
    return { map: t, roughness: 0.45 };
  }
  const { map, normalMap, roughnessMap } = cache.get(def);
  return { map, normalMap, roughnessMap, color: new THREE.Color().setRGB(2.6, 2.1, 1.6, THREE.LinearSRGBColorSpace) };
}
