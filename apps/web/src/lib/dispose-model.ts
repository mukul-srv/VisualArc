import type * as THREE from "three";

/** Free a loaded model's GPU memory: geometry, materials, the original material of a finish swap, and the
 *  contact shadow's canvas texture (a material's dispose does not free its map). */
export function disposeModel(model: THREE.Object3D): void {
  model.traverse((o) => {
    const m = o as THREE.Mesh;
    m.geometry?.dispose();
    [m.material].flat().forEach((x) => x?.dispose());
    for (const kept of ["originalMaterial", "plain", "glazed"]) (m.userData?.[kept] as THREE.Material | undefined)?.dispose(); // swapped out: see finishes and door-decor
    if (m.userData?.relief) [m.material].flat().forEach((x) => (x as THREE.MeshBasicMaterial | undefined)?.map?.dispose());
  });
}
