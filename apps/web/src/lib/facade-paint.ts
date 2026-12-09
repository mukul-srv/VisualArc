// Staged facade finishes (viewer only, never saved): the engine's `facade_part` meshes (skin on the exterior
// wall faces, plinth, sills, lintels, reveals, step, canopy, posts) get a colour per part and style, the same way
// `paintStaged` tints walls. Parts of one kind share one GLB material, so one colour per kind is set.
// Bake: parts are closed solids and are baked like walls (not in bake.ts OPEN_TOP), so BAKE_VERSION stays.
// Walking: the plinth is 25 mm proud, a step not a wall, so it is not an obstruction (walk.ts OBSTRUCTIONS).
import * as THREE from "three";
import type { StyleId } from "./finishes";

export type FacadePart = "skin" | "plinth" | "sill" | "lintel" | "reveal" | "step" | "canopy" | "post";

/** Render walls, stone base and dressings, painted canopy and posts, per style. */
export const FACADE: Record<StyleId, Record<FacadePart, string>> = {
  warm: { skin: "#e0cfb8", plinth: "#8f8578", sill: "#d6cdbd", lintel: "#d6cdbd", reveal: "#e0cfb8", step: "#b9b0a2", canopy: "#f4efe6", post: "#f4efe6" },
  light: { skin: "#f1eee7", plinth: "#a39d92", sill: "#e2ded5", lintel: "#e2ded5", reveal: "#f1eee7", step: "#c8c3b9", canopy: "#ffffff", post: "#ffffff" },
  dark: { skin: "#8d857b", plinth: "#4f4a44", sill: "#6c655d", lintel: "#6c655d", reveal: "#8d857b", step: "#5d5750", canopy: "#3b332d", post: "#3b332d" },
};

/** Colour every facade part for `style`; null restores the engine's own colours. */
export function paintFacade(root: THREE.Object3D, style: StyleId | null): void {
  root.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh || m.userData?.type !== "facade_part") return;
    const mat = m.material as THREE.MeshStandardMaterial;
    const engine = (mat.userData.engineColor ??= mat.color.getHex()) as number;
    const colour = style ? FACADE[style][m.userData.part as FacadePart] : undefined;
    mat.color.set(colour ?? engine);
  });
}
