import * as THREE from "three";
import { expect, test, vi } from "vitest";
import { disposeCopy, highlightCopy } from "./highlight-material";

test("copies glow, originals stay, copies dispose", () => {
  const a = new THREE.MeshStandardMaterial();
  const b = new THREE.MeshBasicMaterial(); // no emissive: still copied
  const one = highlightCopy(a, "#ff0000") as THREE.MeshStandardMaterial;
  expect(one).not.toBe(a);
  expect(one.emissiveIntensity).toBe(0.6);
  expect(a.emissiveIntensity).toBe(1);
  const many = highlightCopy([a, b], "#ff0000") as THREE.Material[];
  expect(many).toHaveLength(2);
  const spy = vi.spyOn(many[0], "dispose");
  disposeCopy(many);
  expect(spy).toHaveBeenCalled();
  expect(a.version).toBe(0);
});
