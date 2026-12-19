import { expect, test } from "vitest";
import * as THREE from "three";
import { moveWithCollision, nearColliders } from "./walk";

const box = (x: number, y: number, z: number, w = 1, h = 2.5, d = 0.2) => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshBasicMaterial());
  m.position.set(x, y + h / 2, z);
  m.updateMatrixWorld(true);
  return m;
};

// a wall across z = -2 among 4000 walls spread far away and on another floor
function scene() {
  const wall = box(0, 0, -2, 6);
  const decoys: THREE.Mesh[] = [];
  for (let i = 0; i < 2000; i++) decoys.push(box(50 + (i % 50) * 2, 0, 50 + Math.floor(i / 50) * 2));
  for (let i = 0; i < 2000; i++) decoys.push(box((i % 50) * 0.5, 3, -2)); // right place, a floor above
  return { wall, all: [wall, ...decoys] };
}

test("the cull keeps the wall in reach and drops distant and other-floor colliders", () => {
  const { wall, all } = scene();
  const near = nearColliders(all, new THREE.Vector3(0, 0, 0), 3, 0);
  expect(near).toContain(wall);
  expect(near.length).toBeLessThan(10);
});

test("walking at the wall stops at it, with or without thousands of other colliders", () => {
  const { wall, all } = scene();
  const end = (colliders: THREE.Mesh[]) => moveWithCollision(new THREE.Vector3(0, 0, 0), new THREE.Vector2(0, -3), 0, colliders).z;
  expect(end(all)).toBeCloseTo(end([wall]), 6);
  expect(end(all)).toBeGreaterThan(-2);
});

test("a collider that moves is culled by where it is now", () => {
  const { wall, all } = scene();
  wall.position.x = 100;
  wall.updateMatrixWorld(true);
  expect(nearColliders(all, new THREE.Vector3(0, 0, 0), 3, 0)).not.toContain(wall);
});
