import { expect, test, vi } from "vitest";
import * as THREE from "three";
import { disposeModel } from "./dispose-model";

test("unloading frees geometry, materials and a relief plane's map, and leaves other maps alone", () => {
  const map = new THREE.Texture();
  const other = new THREE.Texture();
  const relief = new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshBasicMaterial({ map }));
  relief.userData.relief = true;
  const wall = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ map: other }));
  const g = new THREE.Group().add(relief, wall);
  const spies = [vi.spyOn(map, "dispose"), vi.spyOn(other, "dispose"), vi.spyOn(relief.geometry, "dispose"), vi.spyOn(wall.material as THREE.Material, "dispose")];
  disposeModel(g);
  expect(spies.map((s) => s.mock.calls.length)).toEqual([1, 0, 1, 1]);
});
