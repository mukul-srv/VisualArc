// Staged default finishes: used only where the user made no choice, never saved, switched with the furniture.
// Floors: the engine's floor mesh is one piece per floor, so per-room floors are thin decals laid on the
// room polygons (viewer-only, not pickable); walls get the style's material through the normal material path.
import * as THREE from "three";
import { roomTypes, typesOf, type FloorIn, type RoomType } from "./furnish";
import { LIBRARY, materialKey, type MaterialDef, type MaterialMap } from "./material-library";

export type StyleId = "warm" | "light" | "dark";
export type Style = { label: string; floor: Record<RoomType, string>; wall: { material: string; tint: string; exterior?: string }; trim: string; ceiling: string; roof: Record<RoofMaterial, string> };

/** The engine's roof material names (one shared GLB material per kind); a style colours each. */
export const ROOF_MATERIALS = ["roof", "roof_flat", "roof_fascia", "roof_soffit", "roof_ridge", "roof_gutter", "roof_gable_wall", "roof_parapet", "roof_coping", "roof_post", "roof_handrail", "roof_baluster"] as const;
export type RoofMaterial = (typeof ROOF_MATERIALS)[number];
const GUTTER_METAL = 0.3;

export const STYLES: Record<StyleId, Style> = {
  warm: {
    label: "Warm",
    floor: { living: "wood-floor-oak", dining: "wood-floor-oak", study: "wood-floor-oak", bedroom: "carpet", hall: "marble", kitchen: "travertine", bath: "tile-white", store: "concrete" },
    wall: { material: "plaster", tint: "#f6ecdd", exterior: "#e0cfb8" }, trim: "#f4efe6", ceiling: "#f4f0e8",
    // clay tiles, white-painted fascia, painted-wood soffit, render and stone coping
    roof: { roof: "#a65a41", roof_flat: "#b5ada0", roof_fascia: "#f1ece2", roof_soffit: "#e4dccd", roof_ridge: "#8a4531", roof_gutter: "#6b7480", roof_gable_wall: "#e0cfb8", roof_parapet: "#e0cfb8", roof_coping: "#d6cfc2", roof_post: "#4d5560", roof_handrail: "#3d444c", roof_baluster: "#6b737c" },
  },
  light: {
    label: "Light",
    floor: { living: "travertine", dining: "travertine", study: "travertine", bedroom: "carpet", hall: "marble", kitchen: "tile-white", bath: "marble", store: "concrete" },
    wall: { material: "plaster", tint: "#ffffff" }, trim: "#ffffff", ceiling: "#fbfbf9",
    // pale zinc sheet
    roof: { roof: "#8b929a", roof_flat: "#c4c1ba", roof_fascia: "#ffffff", roof_soffit: "#f3f1ec", roof_ridge: "#6e757e", roof_gutter: "#9aa1a8", roof_gable_wall: "#ffffff", roof_parapet: "#ffffff", roof_coping: "#e4e2dc", roof_post: "#9aa1a8", roof_handrail: "#6e757e", roof_baluster: "#b8bec4" },
  },
  dark: {
    label: "Dark",
    floor: { living: "wood-floor", dining: "wood-floor", study: "wood-floor", bedroom: "wood-floor", hall: "marble", kitchen: "marble", bath: "travertine", store: "concrete" },
    wall: { material: "plaster", tint: "#8d857b" }, trim: "#3b332d", ceiling: "#cdc6bb",
    // charcoal slate, stained-wood fascia
    roof: { roof: "#3c4148", roof_flat: "#6a655e", roof_fascia: "#4a3a2e", roof_soffit: "#6b5a4a", roof_ridge: "#2b2f34", roof_gutter: "#555d66", roof_gable_wall: "#8d857b", roof_parapet: "#8d857b", roof_coping: "#5b5650", roof_post: "#2b2f34", roof_handrail: "#1f2328", roof_baluster: "#3c4148" },
  },
};

/** Library id for a room's own label (null: the name says nothing, the floor is left as it is). */
export const floorFinish = (name: string, style: StyleId = "warm"): string | null => {
  const t = roomTypes(name)[0];
  return t ? STYLES[style].floor[t] : null;
};

const ofType = (root: THREE.Object3D, type: string) => {
  const out: THREE.Mesh[] = [];
  root.traverse((o) => (o as THREE.Mesh).isMesh && o.userData?.type === type && o.userData.id && out.push(o as THREE.Mesh));
  return out;
};

const walls = (root: THREE.Object3D) => [...ofType(root, "wall"), ...ofType(root, "junction")];

/** The style's wall material for every wall and junction the user left alone; a user's own entry is never overridden. */
export function defaultMaterials(root: THREE.Object3D, floorId: string, user: MaterialMap, style: StyleId = "warm"): MaterialMap {
  const out: MaterialMap = {};
  for (const w of walls(root)) {
    const k = materialKey(floorId, w.userData.id);
    if (!user[k]) out[k] = STYLES[style].wall.material;
  }
  return { ...out, ...user };
}

/** The style's wall tint and ceiling colour, after the materials are applied. `style` null (not staged) restores
 *  both; a wall or ceiling with the user's own material keeps its true colour. */
export function paintStaged(root: THREE.Object3D, floorId: string, user: MaterialMap, style: StyleId | null): void {
  const chosen = (m: THREE.Mesh) => !!user[materialKey(floorId, m.userData.id)];
  for (const w of walls(root)) {
    if (!w.userData.appliedMaterial) continue; // the engine's own material: never recoloured here
    // the staged material has no kind name, so applyWarmPalette skips it: the engine's own name says "exterior"
    const outside = (w.userData.originalMaterial as THREE.Material | undefined)?.name === "wall_exterior";
    const wall = style && !chosen(w) ? STYLES[style].wall : null;
    // the tint multiplies the grey plaster scan, so the warm exterior one lands near WARM.wall_exterior
    (w.material as THREE.MeshStandardMaterial).color.set(wall ? (outside && wall.exterior) || wall.tint : "#ffffff");
  }
  root.traverse((o) => {
    const c = o as THREE.Mesh;
    if (!c.isMesh || c.userData.type !== "ceiling" || c.userData.appliedMaterial) return;
    const m = c.material as THREE.MeshStandardMaterial;
    const engine = (m.userData.engineColor ??= m.color.getHex()) as number;
    m.color.set(style && !chosen(c) ? STYLES[style].ceiling : engine);
  });
}

/** Library sets under the roof and its parts (the colour above tints them): tile, zinc sheet or slate per style. */
export const ROOF_FINISH: Record<StyleId, Partial<Record<RoofMaterial, string>>> = {
  warm: { roof: "roof-tile", roof_flat: "concrete", roof_gable_wall: "plaster", roof_parapet: "plaster", roof_coping: "stone" },
  light: { roof: "metal", roof_flat: "concrete", roof_gable_wall: "plaster", roof_parapet: "plaster", roof_coping: "stone" },
  dark: { roof: "roof-tile", roof_flat: "concrete", roof_gable_wall: "plaster", roof_parapet: "plaster", roof_coping: "stone" },
};

type TextureSet = Pick<THREE.MeshStandardMaterialParameters, "map" | "normalMap" | "roughnessMap">;
/** Put a library set on a shared GLB material (UVs are metres, the set carries its own repeat); null takes it off. */
export function setLook(m: THREE.MeshStandardMaterial, id: string | null | undefined, tex?: (def: MaterialDef) => TextureSet): void {
  const def = tex && id ? LIBRARY.find((d) => d.id === id) : undefined;
  const t = def && tex ? tex(def) : undefined;
  if (m.map === (t?.map ?? null)) return;
  m.map = t?.map ?? null;
  m.normalMap = t?.normalMap ?? null;
  m.roughnessMap = t?.roughnessMap ?? null;
  m.needsUpdate = true;
}

/** The style's roof colours on the roof and its parts (shared GLB materials, found by name); `style` null puts the
 *  engine colours back. Independent of the UI theme. With `tex`, the style's tile, sheet or render shows on them. */
export function paintRoof(root: THREE.Object3D, style: StyleId | null, tex?: (def: MaterialDef) => TextureSet): void {
  const seen = new Set<THREE.Material>();
  root.traverse((o) => {
    const c = o as THREE.Mesh;
    if (!c.isMesh || (c.userData.type !== "roof" && c.userData.type !== "roof_part") || c.userData.appliedMaterial) return;
    const m = c.material as THREE.MeshStandardMaterial;
    if (seen.has(m) || !(ROOF_MATERIALS as readonly string[]).includes(m.name)) return;
    seen.add(m);
    const engine = (m.userData.engineColor ??= m.color.getHex()) as number;
    const engineMetal = (m.userData.engineMetal ??= m.metalness) as number;
    m.color.set(style ? STYLES[style].roof[m.name as RoofMaterial] : engine);
    m.metalness = style && m.name === "roof_gutter" ? GUTTER_METAL : engineMetal;
    const id = style ? ROOF_FINISH[style][m.name as RoofMaterial] : null;
    setLook(m, id, tex);
    if (id === "metal" && m.map) m.metalness = GUTTER_METAL; // the library's 0.8 goes black without reflections (Low)
  });
}

/** True when the user chose a material for this floor's own floor mesh: the room decals then stay off. */
export const userChoseFloor = (root: THREE.Object3D, floorId: string, user: MaterialMap) =>
  ofType(root, "floor_boundary").some((m) => !!user[materialKey(floorId, m.userData.id)]);

/** One decal per named room, grouped by finish. `y0` is the finished floor; textures come from the shared cache. */
export function buildFloorFinishes(floor: FloorIn, y0: number, textures: (def: MaterialDef) => Partial<THREE.MeshStandardMaterialParameters>, style: StyleId = "warm"): { group: THREE.Group; count: number } {
  const group = new THREE.Group();
  group.name = "staged-finishes";
  group.userData = { decor: true, finishes: true };
  const mats = new Map<string, THREE.MeshStandardMaterial>(); // one per finish and floor: ghosting edits its material
  for (const r of floor.rooms) {
    const t = typesOf(r)[0];
    const id = t ? STYLES[style].floor[t] : null;
    const def = LIBRARY.find((m) => m.id === id);
    if (!def || r.polygon.length < 3) continue;
    const ring = (p: [number, number][]) => p.map(([x, y]) => new THREE.Vector2(x / 1000, y / 1000));
    const shape = new THREE.Shape(ring(r.polygon));
    shape.holes = (r.holes ?? []).map((h) => new THREE.Path(ring(h)));
    const geo = new THREE.ShapeGeometry(shape);
    geo.rotateX(-Math.PI / 2); // plan (x, y) to three (x, -y); UVs stay in metres like the engine's
    let mat = mats.get(def.id);
    // a constant depth offset only: a slope factor drew this floor over the rugs when seen at an angle
    if (!mat) mats.set(def.id, (mat = new THREE.MeshStandardMaterial({ roughness: 1, ...textures(def), polygonOffset: true, polygonOffsetUnits: -4 })));
    const m = new THREE.Mesh(geo, mat);
    m.position.y = y0 + 0.002;
    m.receiveShadow = true;
    m.userData = { decor: true, room: r.id };
    m.raycast = () => {};
    group.add(m);
  }
  return { group, count: group.children.length };
}
