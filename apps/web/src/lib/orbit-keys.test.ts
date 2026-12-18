import { expect, test } from "vitest";
import * as THREE from "three";
import { orbitKey } from "./orbit-keys";

const from = new THREE.Vector3(4, 3, 4);

test("left and right orbit at a constant distance", () => {
  const r = orbitKey(from, "ArrowRight")!;
  expect(r.length()).toBeCloseTo(from.length());
  expect(r.y).toBeCloseTo(from.y);
  expect(r.distanceTo(from)).toBeGreaterThan(0.1);
});

test("plus and minus dolly, and the polar angle stays off the poles", () => {
  expect(orbitKey(from, "+")!.length()).toBeLessThan(from.length());
  expect(orbitKey(from, "-")!.length()).toBeGreaterThan(from.length());
  let v = from;
  for (let i = 0; i < 50; i++) v = orbitKey(v, "ArrowUp")!;
  expect(v.y / v.length()).toBeLessThan(1);
});

test("other keys are ignored", () => {
  expect(orbitKey(from, "a")).toBeNull();
});
