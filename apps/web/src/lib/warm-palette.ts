import * as THREE from "three";

// Viewer-only look: warm neutrals over the engine's kind-named GLB materials, exterior darker than interior.
// The GLB, its exports and the Accuracy preset keep the engine palette.
export const WARM: Record<string, string> = {
  wall_exterior: "#b9a894",
  wall_interior: "#ece6da",
  wall_neutral: "#cfc9bd",
  floor_boundary: "#b79f84",
  slab: "#8f867a",
  roof: "#8e7566",
  opening_leaf: "#80593c",
  opening_frame: "#5d4a3b",
};

/** `floorMap`: a shipped texture laid on floors while the warm look is on (UVs are metres). */
export function applyWarmPalette(root: THREE.Object3D, on: boolean, floorMap?: THREE.Texture): void {
  root.traverse((o) => {
    for (const m of [(o as THREE.Mesh).material].flat()) {
      const mat = m as THREE.MeshStandardMaterial | undefined;
      const warm = mat && WARM[mat.name];
      if (!mat || !warm) continue;
      const engine = (mat.userData.engineColor ??= mat.color.getHex()) as number;
      mat.color.set(on ? warm : engine);
      if (mat.name !== "floor_boundary" || !floorMap) continue;
      const map = on ? floorMap : null;
      if (map) mat.color.setRGB(2.4, 2.2, 1.9); // lifts the dark scan to a light oak (linear space, above 1 is fine)
      if (mat.map !== map) {
        mat.map = map;
        mat.needsUpdate = true;
      }
    }
  });
}
