// Roof and ceiling visibility, free of the DOM so they are unit-testable.
import * as THREE from "three";

const meshesOf = (model: THREE.Object3D, ...types: string[]) => {
  const out: THREE.Mesh[] = [];
  model.traverse((o) => {
    if ((o as THREE.Mesh).isMesh && types.includes(o.userData?.type)) out.push(o as THREE.Mesh);
  });
  return out;
};

/** The roof surface and its parts (fascia, soffit, ridge, parapet, coping, gutter): they show and hide together. */
export const roofs = (model: THREE.Object3D) => meshesOf(model, "roof", "roof_part");
export const hasRoof = (model: THREE.Object3D) => roofs(model).length > 0;

export function setRoofVisible(model: THREE.Object3D, visible: boolean): void {
  for (const r of roofs(model)) r.visible = visible;
}

export const hasCeiling = (model: THREE.Object3D) => meshesOf(model, "ceiling").length > 0;

/** The GLB's own ceilings, shown or hidden (only a walking camera draws them, see CEILING_LAYER). With the
 *  default presets wall height = ceiling height, so a ceiling and the roof's underside are one plane: the
 *  depth offset lets the ceiling win there instead of z-fighting. */
export function setCeilingVisible(model: THREE.Object3D, on: boolean): void {
  for (const c of meshesOf(model, "ceiling")) {
    c.visible = on;
    for (const m of [c.material].flat()) Object.assign(m, { polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
  }
}
