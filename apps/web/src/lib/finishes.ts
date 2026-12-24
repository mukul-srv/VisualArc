// Staged default finishes: used only where the user made no choice, never saved, switched with the furniture.
// Floors: the engine's floor mesh is one piece per floor, so per-room floors are thin decals laid on the
// room polygons (viewer-only, not pickable); walls get the style's material through the normal material path.
import * as THREE from "three";
import { roomTypes, typesOf, type FloorIn, type RoomType } from "./furnish";
import { LIBRARY, materialKey, type MaterialDef, type MaterialMap } from "./material-library";

export type StyleId = "warm" | "light" | "dark";
export type Style = { label: string; floor: Record<RoomType, string>; wall: { material: string; tint: string; exterior?: string }; trim: string; ceiling: string; roof: Record<Exclude<RoofMaterial, "roof" | "roof_ridge">, string> }; // the roof and its ridge: COVERINGS

/** The engine's roof material names (one shared GLB material per kind); a style colours each. */
export const ROOF_MATERIALS = ["roof", "roof_flat", "roof_fascia", "roof_soffit", "roof_ridge", "roof_gutter", "roof_gable_wall", "roof_parapet", "roof_coping", "roof_post", "roof_handrail", "roof_baluster", "roof_cabin", "roof_cabin_roof", "roof_cabin_door"] as const;
export type RoofMaterial = (typeof ROOF_MATERIALS)[number];
const GUTTER_METAL = 0.3;

export const STYLES: Record<StyleId, Style> = {
  warm: {
    label: "Warm",
    floor: { living: "wood-floor-oak", dining: "wood-floor-oak", study: "wood-floor-oak", bedroom: "carpet", hall: "marble", kitchen: "travertine", bath: "tile-white", store: "concrete" },
    wall: { material: "plaster", tint: "#f6ecdd", exterior: "#e0cfb8" }, trim: "#f4efe6", ceiling: "#f4f0e8",
    // clay tiles, white-painted fascia, painted-wood soffit, render and stone coping
    roof: { roof_flat: "#b5ada0", roof_fascia: "#f1ece2", roof_soffit: "#e4dccd", roof_gutter: "#e9e1d4", roof_gable_wall: "#e0cfb8", roof_parapet: "#e0cfb8", roof_coping: "#d6cfc2", roof_post: "#4d5560", roof_handrail: "#3d444c", roof_baluster: "#6b737c", roof_cabin: "#e0cfb8", roof_cabin_roof: "#d6cdbd", roof_cabin_door: "#7a5a40" },
  },
  light: {
    label: "Light",
    floor: { living: "travertine", dining: "travertine", study: "travertine", bedroom: "carpet", hall: "marble", kitchen: "tile-white", bath: "marble", store: "concrete" },
    wall: { material: "plaster", tint: "#ffffff" }, trim: "#ffffff", ceiling: "#fbfbf9",
    // pale zinc sheet
    roof: { roof_flat: "#c4c1ba", roof_fascia: "#ffffff", roof_soffit: "#f3f1ec", roof_gutter: "#f2f1ee", roof_gable_wall: "#ffffff", roof_parapet: "#ffffff", roof_coping: "#e4e2dc", roof_post: "#9aa1a8", roof_handrail: "#6e757e", roof_baluster: "#b8bec4", roof_cabin: "#ffffff", roof_cabin_roof: "#e2ded5", roof_cabin_door: "#8a7762" },
  },
  dark: {
    label: "Dark",
    floor: { living: "wood-floor", dining: "wood-floor", study: "wood-floor", bedroom: "wood-floor", hall: "marble", kitchen: "marble", bath: "travertine", store: "concrete" },
    wall: { material: "plaster", tint: "#8d857b" }, trim: "#3b332d", ceiling: "#ece7df",
    // charcoal slate, stained-wood fascia
    roof: { roof_flat: "#6a655e", roof_fascia: "#4a3a2e", roof_soffit: "#6b5a4a", roof_gutter: "#403731", roof_gable_wall: "#8d857b", roof_parapet: "#8d857b", roof_coping: "#77716a", roof_post: "#2b2f34", roof_handrail: "#1f2328", roof_baluster: "#3c4148", roof_cabin: "#8d857b", roof_cabin_roof: "#6c655d", roof_cabin_door: "#4a3a2e" },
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

/** Library sets under the roof's parts (the colour above tints them). The roof itself follows its covering. */
export const ROOF_FINISH: Partial<Record<RoofMaterial, string>> = {
  roof_gable_wall: "plaster", roof_parapet: "plaster", roof_cabin: "plaster", roof_coping: "concrete", roof_cabin_roof: "concrete",
};

/** What the engine says a roof is covered with (house style), as a library set and its true colour per style. */
export type Covering = "tile" | "shingle" | "metal" | "slate" | "membrane" | "mosaic";
export const COVERINGS: Record<Covering, { set: string; colour: Record<StyleId, string> }> = {
  tile: { set: "roof-tile", colour: { warm: "#a2573b", light: "#a66b50", dark: "#45474a" } },
  shingle: { set: "roof-shingle", colour: { warm: "#574f47", light: "#6f7276", dark: "#46484c" } },
  metal: { set: "roof-metal", colour: { warm: "#8c4a38", light: "#a9b0b6", dark: "#43494f" } },
  slate: { set: "roof-slate", colour: { warm: "#6d6f73", light: "#858a90", dark: "#42464c" } },
  membrane: { set: "roof-membrane", colour: { warm: "#b8b2a7", light: "#c3c2bf", dark: "#86827c" } },
  mosaic: { set: "roof-mosaic", colour: { warm: "#c2bbac", light: "#c4c2bd", dark: "#bdb9b2" } },
};
const RIDGE_SHADE = 0.72; // ridge and hip caps: the roof's own colour, a little darker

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

/** The factor that turns a set of mean colour `mean` into `colour`: never above 1, which glTF cannot store. */
export function tint(colour: string, mean = "#ffffff"): THREE.Color {
  const [c, m] = [new THREE.Color(colour), new THREE.Color(mean)];
  return c.setRGB(Math.min(1, c.r / m.r), Math.min(1, c.g / m.g), Math.min(1, c.b / m.b));
}

/** `colour` as it has to be put on a material that shows library set `id` (sets with a known mean keep it true). */
export const worn = (colour: string, id: string | null | undefined, textured: boolean): THREE.Color =>
  textured ? tint(colour, LIBRARY.find((d) => d.id === id)?.mean) : new THREE.Color(colour);

/** A covering's set and colour on a material. */
export function paintCovering(m: THREE.MeshStandardMaterial, covering: Covering, style: StyleId, tex?: (def: MaterialDef) => TextureSet): void {
  const { set, colour } = COVERINGS[covering];
  setLook(m, set, tex);
  m.color.copy(worn(colour[style], set, !!m.map));
  if (covering === "metal") m.metalness = GUTTER_METAL; // more goes black without reflections (Low)
}

/** The style's roof colours on the roof and its parts (shared GLB materials, found by name); `style` null puts the
 *  engine colours back. Independent of the UI theme. With `tex`, the style's tile, sheet or render shows on them. */
export function paintRoof(root: THREE.Object3D, style: StyleId | null, tex?: (def: MaterialDef) => TextureSet): void {
  const seen = new Set<THREE.Material>();
  let sloped: Covering | undefined; // the ridge caps carry no covering of their own
  root.traverse((o) => {
    if (o.userData?.type === "roof" && (o as THREE.Mesh).isMesh && ((o as THREE.Mesh).material as THREE.Material).name === "roof") sloped ??= o.userData.covering ?? "tile";
  });
  root.traverse((o) => {
    const c = o as THREE.Mesh;
    if (!c.isMesh || (c.userData.type !== "roof" && c.userData.type !== "roof_part") || c.userData.appliedMaterial) return;
    const m = c.material as THREE.MeshStandardMaterial;
    if (seen.has(m) || !(ROOF_MATERIALS as readonly string[]).includes(m.name)) return;
    seen.add(m);
    const engine = (m.userData.engineColor ??= m.color.getHex()) as number;
    const engineMetal = (m.userData.engineMetal ??= m.metalness) as number;
    m.metalness = style && m.name === "roof_gutter" ? GUTTER_METAL : engineMetal;
    if (!style) return void (m.color.set(engine), setLook(m, null));
    if (m.name === "roof_ridge" || m.name === "roof") {
      // a model made before coverings were recorded: tiles
      const covering = (m.name === "roof" ? (c.userData.covering as Covering | null) : sloped) ?? "tile";
      paintCovering(m, covering, style, m.name === "roof" || covering === "tile" ? tex : undefined);
      if (m.name === "roof_ridge") m.color.multiplyScalar(RIDGE_SHADE);
      return;
    }
    const covering = c.userData.covering as Covering | undefined;
    if (covering && m.name === "roof_flat") return paintCovering(m, covering, style, tex);
    const set = m.name === "roof_flat" ? "concrete" : ROOF_FINISH[m.name as RoofMaterial];
    setLook(m, set, tex);
    m.color.copy(worn(STYLES[style].roof[m.name as keyof Style["roof"]], set, !!m.map));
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
