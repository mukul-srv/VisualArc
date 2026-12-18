import * as THREE from "three";

type Mat = THREE.Material | THREE.Material[];
const glow = (m: THREE.Material, color: THREE.ColorRepresentation) => {
  const s = m as THREE.MeshStandardMaterial;
  if (s.emissive) {
    s.emissive.set(color);
    s.emissiveIntensity = 0.6;
  }
};

/** A glowing copy of a mesh material (or of each entry of a material array). The caller disposes it with `disposeCopy`. */
export function highlightCopy(material: Mat, color: THREE.ColorRepresentation): Mat {
  const copy = Array.isArray(material) ? material.map((m) => m.clone()) : material.clone();
  (Array.isArray(copy) ? copy : [copy]).forEach((m) => glow(m, color));
  return copy;
}

/** Frees a copy made by `highlightCopy` (the original is never touched). */
export const disposeCopy = (copy: Mat) => (Array.isArray(copy) ? copy : [copy]).forEach((m) => m.dispose());
