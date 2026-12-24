import * as THREE from "three";
import { expect, test } from "vitest";
import { FACADE, facadeSize, hasFacade, paintFacade, PORCH_FLOOR, setFacadeVisible } from "./facade-paint";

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

test("the facade switch hides and shows every facade part and nothing else", () => {
  const g = new THREE.Group();
  const wall = new THREE.Mesh(new THREE.BoxGeometry());
  wall.userData = { type: "wall" };
  g.add(wall, part("skin"), part("plinth"), part("canopy"));
  expect(hasFacade(g)).toBe(true);
  setFacadeVisible(g, false);
  expect(g.children.map((c) => c.visible)).toEqual([true, false, false, false]);
  setFacadeVisible(g, true);
  expect(g.children.every((c) => c.visible)).toBe(true);
  expect(hasFacade(new THREE.Group().add(wall))).toBe(false);
});

test("a part's height and projection come from its mesh, also on a turned wall", () => {
  const sill = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.04, 0.08)); // 1.2 m long, 80 mm out
  sill.userData = { type: "facade_part", part: "sill" };
  sill.rotation.y = Math.PI / 6;
  sill.position.set(3, 1, -2);
  const s = facadeSize(sill);
  expect(s.height).toBeCloseTo(0.04, 6);
  expect(s.projection).toBeCloseTo(0.08, 2);
  const plinth = new THREE.Mesh(new THREE.BoxGeometry(5, 0.45, 5));
  plinth.userData = { type: "facade_part", part: "plinth" };
  expect(facadeSize(plinth)).toEqual({ height: expect.closeTo(0.45, 6) });
});

test("with a texture source the skin shows render and the plinth concrete; null style takes them off; no source changes nothing", () => {
  const set = (id: string) => ({ map: new THREE.Texture(), normalMap: new THREE.Texture(), roughnessMap: new THREE.Texture(), id });
  const used: string[] = [];
  const tex = (def: { id: string }) => (used.push(def.id), set(def.id));
  const g = new THREE.Group();
  const [skin, plinth, sill] = [part("skin"), part("plinth"), part("sill")];
  g.add(skin, plinth, sill);
  paintFacade(g, "warm");
  expect((skin.material as THREE.MeshStandardMaterial).map).toBeNull();
  paintFacade(g, "warm", tex);
  expect(new Set(used)).toEqual(new Set(["plaster", "concrete"]));
  expect((skin.material as THREE.MeshStandardMaterial).map).not.toBeNull();
  expect((plinth.material as THREE.MeshStandardMaterial).normalMap).not.toBeNull();
  expect((sill.material as THREE.MeshStandardMaterial).map).toBeNull(); // dressings stay plain
  paintFacade(g, null, tex);
  expect((skin.material as THREE.MeshStandardMaterial).map).toBeNull();
});

test("a porch floor gets outdoor tile, unless the user chose its material", () => {
  const floor = (applied?: string) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ color: "#123456" }));
    m.userData = { type: "balcony", id: "b", appliedMaterial: applied };
    return m;
  };
  const [own, chosen] = [floor(), floor("marble")];
  const g = new THREE.Group().add(own, chosen);
  paintFacade(g, "warm");
  expect("#" + own.material.color.getHexString()).toBe(PORCH_FLOOR.colour.warm);
  expect("#" + chosen.material.color.getHexString()).toBe("#123456");
  paintFacade(g, null);
  expect("#" + own.material.color.getHexString()).toBe("#123456");
});
