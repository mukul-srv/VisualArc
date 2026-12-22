import type * as THREE from "three";
import { buildDoors, type Door } from "./doors";
import { layerCeilings } from "./walk";

/** Put one loaded floor model into the scene as the viewer shows it; returns its doors. `prepare` is the rig's. */
export function mountFloor(group: THREE.Group, root: THREE.Object3D, floorId: string | null, prepare: (root: THREE.Object3D) => void): Door[] {
  root.userData.floorRoot = true;
  root.userData.floorId = floorId;
  group.add(root);
  layerCeilings(root);
  prepare(root);
  return buildDoors(root);
}
