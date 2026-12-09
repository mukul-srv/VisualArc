import * as THREE from "three";
import { expect, test } from "vitest";
import { FACADE, paintFacade } from "./facade-paint";

const part = (p: string) => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ color: "#123456" }));
  m.userData = { type: "facade_part", part: p, id: p };
  return m;
};

test("each facade part gets its style colour, null restores the engine colour, other meshes are untouched", () => {
  const g = new THREE.Group();
  const [skin, plinth] = [part("skin"), part("plinth")];
  const wall = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ color: "#abcdef" }));
  wall.userData = { type: "wall", id: "w" };
  g.add(skin, plinth, wall);
  paintFacade(g, "dark");
  expect(skin.material).not.toBe(plinth.material);
  expect((skin.material as THREE.MeshStandardMaterial).color.getHexString()).toBe(FACADE.dark.skin.slice(1));
  expect((plinth.material as THREE.MeshStandardMaterial).color.getHexString()).toBe(FACADE.dark.plinth.slice(1));
  expect((wall.material as THREE.MeshStandardMaterial).color.getHexString()).toBe("abcdef");
  paintFacade(g, null);
  expect((skin.material as THREE.MeshStandardMaterial).color.getHexString()).toBe("123456");
});
