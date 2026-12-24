// Staged facade finishes (viewer only, never saved): the engine's `facade_part` meshes (skin on the exterior
// wall faces, plinth, sills, lintels, reveals, step, canopy, posts) get a colour per part and style, the same way
// `paintStaged` tints walls. Parts of one kind share one GLB material, so one colour per kind is set.
// Bake: parts are closed solids and are baked like walls (not in bake.ts OPEN_TOP), so BAKE_VERSION stays.
// Walking: the plinth is 25 mm proud, a step not a wall, so it is not an obstruction (walk.ts OBSTRUCTIONS).
import * as THREE from "three";
import { paintCovering, setLook, worn, type Covering, type StyleId } from "./finishes";

export type FacadePart = "skin" | "plinth" | "sill" | "lintel" | "reveal" | "step" | "canopy" | "post" | "sunshade" | "veranda_post" | "veranda_flashing";

/** Render walls, stone base and dressings, painted canopy and posts, per style. */
export const FACADE: Record<StyleId, Record<FacadePart, string>> = {
  warm: { skin: "#e0cfb8", plinth: "#8f8578", sill: "#d6cdbd", lintel: "#d6cdbd", reveal: "#e0cfb8", step: "#b9b0a2", canopy: "#f4efe6", post: "#f4efe6", sunshade: "#e6dccb", veranda_post: "#efe8dc", veranda_flashing: "#8b8378" },
  light: { skin: "#f1eee7", plinth: "#a39d92", sill: "#e2ded5", lintel: "#e2ded5", reveal: "#f1eee7", step: "#c8c3b9", canopy: "#ffffff", post: "#ffffff", sunshade: "#ebe8e1", veranda_post: "#ffffff", veranda_flashing: "#9ba1a6" },
  dark: { skin: "#8d857b", plinth: "#4f4a44", sill: "#6c655d", lintel: "#6c655d", reveal: "#8d857b", step: "#5d5750", canopy: "#3b332d", post: "#3b332d", sunshade: "#5d5750", veranda_post: "#3b332d", veranda_flashing: "#3a3c40" },
};

/** Porch, veranda and balcony floors: outdoor tile. */
export const PORCH_FLOOR = { set: "travertine", colour: { warm: "#cdbfa9", light: "#cfcac0", dark: "#7d766c" } satisfies Record<StyleId, string> };

/** Library set under a part's colour: render on the walls, concrete on the base and the step. */
export const FACADE_FINISH: Partial<Record<FacadePart, string>> = { skin: "plaster", reveal: "plaster", plinth: "concrete", step: "concrete" };

/** Colour every facade part for `style`; null restores the engine's own colours. With `tex`, the finish shows too. */
export function paintFacade(root: THREE.Object3D, style: StyleId | null, tex?: Parameters<typeof setLook>[2]): void {
  root.traverse((o) => {
    const m = o as THREE.Mesh;
    const porch = m.userData?.type === "balcony" && !m.userData.appliedMaterial;
    if (!m.isMesh || (m.userData?.type !== "facade_part" && !porch)) return;
    const mat = m.material as THREE.MeshStandardMaterial;
    const engine = (mat.userData.engineColor ??= mat.color.getHex()) as number;
    const engineMetal = (mat.userData.engineMetal ??= mat.metalness) as number;
    mat.metalness = engineMetal;
    if (style && m.userData.part === "veranda_roof") return paintCovering(mat, (m.userData.covering as Covering | null) ?? "membrane", style, tex);
    const colour = !style ? undefined : porch ? PORCH_FLOOR.colour[style] : FACADE[style][m.userData.part as FacadePart];
    const set = !style ? null : porch ? PORCH_FLOOR.set : FACADE_FINISH[m.userData.part as FacadePart];
    setLook(mat, set, tex);
    if (colour) mat.color.copy(worn(colour, set, !!mat.map));
    else mat.color.set(engine);
  });
}

const facadeParts = (root: THREE.Object3D) => {
  const out: THREE.Mesh[] = [];
  root.traverse((o) => (o as THREE.Mesh).isMesh && o.userData?.type === "facade_part" && out.push(o as THREE.Mesh));
  return out;
};
export const hasFacade = (root: THREE.Object3D) => facadeParts(root).length > 0;

/** Show or hide every facade part (the viewer's Facade switch); the walls underneath are untouched, so they show plain.
 *  Hidden parts leave the bake signature (bake.ts skips invisible meshes), so a bake made with them still matches when
 *  they return and one made without them is its own: BAKE_VERSION stays. Picking skips hidden parts (pick.ts). */
export function setFacadeVisible(root: THREE.Object3D, on: boolean): void {
  for (const m of facadeParts(root)) m.visible = on;
}

const STICKS_OUT = new Set(["sill", "lintel", "step", "canopy", "sunshade"]); // single bars; a plinth or skin ring has no one depth
/** Height of a facade part and, for a bar-shaped one, how far it sticks out of its wall (metres, from the mesh):
 *  the short side of the smallest turned rectangle round its plan points, so slanted walls work too.
 *  shortcut: 0.1 degree steps (about 2 mm per metre of length), enough for a label in whole millimetres of a part. */
export function facadeSize(mesh: THREE.Mesh): { height: number; projection?: number } {
  mesh.updateWorldMatrix(true, false);
  const pos = mesh.geometry.getAttribute("position");
  const v = new THREE.Vector3();
  const pts: [number, number][] = [];
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < pos.count; i++) {
    v.fromBufferAttribute(pos, i).applyMatrix4(mesh.matrixWorld);
    pts.push([v.x, v.z]);
    lo = Math.min(lo, v.y);
    hi = Math.max(hi, v.y);
  }
  const height = hi - lo;
  if (!STICKS_OUT.has(mesh.userData.part)) return { height };
  let best = { area: Infinity, short: 0 };
  for (let a = 0; a < 900; a++) {
    const c = Math.cos((a * Math.PI) / 1800), s = Math.sin((a * Math.PI) / 1800);
    let u0 = Infinity, u1 = -Infinity, w0 = Infinity, w1 = -Infinity;
    for (const [x, z] of pts) {
      const u = x * c + z * s, w = -x * s + z * c;
      u0 = Math.min(u0, u); u1 = Math.max(u1, u);
      w0 = Math.min(w0, w); w1 = Math.max(w1, w);
    }
    const area = (u1 - u0) * (w1 - w0);
    if (area < best.area - 1e-12) best = { area, short: Math.min(u1 - u0, w1 - w0) };
  }
  return { height, projection: best.short };
}
