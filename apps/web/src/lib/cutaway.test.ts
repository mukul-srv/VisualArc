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

test("a clipped wall gets a lid at the cut, shown only while the cut is on; outlines of other things stay whole", () => {
  const g = new THREE.Group();
  const wall = mesh("wall");
  wall.geometry = new THREE.BoxGeometry(2, 2.7, 0.2).translate(0, 1.35, 0);
  const lineOf = (parent: THREE.Object3D) => {
    const l = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial());
    parent.add(l);
    return l;
  };
  const wallLines = lineOf(g);
  const stray = lineOf(mesh("stair"));
  const stairHost = stray.parent as THREE.Mesh;
  g.add(wall, stairHost);
  const plane = cutPlane(1.2);
  applyCutaway(g, plane, 1.2);
  const cap = wall.children.find((c) => c.userData.cap) as THREE.Mesh;
  expect(cap.visible).toBe(true);
  const box = new THREE.Box3().setFromObject(cap);
  expect(box.min.y).toBeCloseTo(1.198);
  expect(box.max.x - box.min.x).toBeCloseTo(2); // the footprint
  expect((wallLines.material as THREE.Material).clippingPlanes).toEqual([plane]);
  expect((stray.material as THREE.Material).clippingPlanes).toBeNull();
  applyCutaway(g, null, 1.2);
  expect(cap.visible).toBe(false);
});
