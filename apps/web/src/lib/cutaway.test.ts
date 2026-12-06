import * as THREE from "three";
import { expect, test } from "vitest";
import { applyCutaway, cutHeight, cutPlane, CUT_M } from "./cutaway";

const mesh = (type: string) => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial());
  m.userData.type = type;
  return m;
};

test("cut height follows the floor root and its floor top", () => {
  expect(cutHeight(3, 0.1)).toBeCloseTo(3 + 0.1 + CUT_M);
  const p = cutPlane(2);
  expect(p.distanceToPoint(new THREE.Vector3(0, 1, 0))).toBeGreaterThan(0); // below the cut: kept
  expect(p.distanceToPoint(new THREE.Vector3(0, 3, 0))).toBeLessThan(0); // above: clipped
});

test("only wall-like meshes are clipped and restore exactly", () => {
  const g = new THREE.Group();
  const [wall, floor] = [mesh("wall"), mesh("floor_boundary")];
  g.add(wall, floor);
  const plane = cutPlane(1.2);
  applyCutaway(g, plane);
  expect((wall.material as THREE.Material).clippingPlanes).toEqual([plane]);
  expect((wall.material as THREE.Material).side).toBe(THREE.DoubleSide);
  expect((floor.material as THREE.Material).clippingPlanes).toBeNull();
  applyCutaway(g, null);
  expect((wall.material as THREE.Material).clippingPlanes).toBeNull();
  expect((wall.material as THREE.Material).side).toBe(THREE.FrontSide);
});
