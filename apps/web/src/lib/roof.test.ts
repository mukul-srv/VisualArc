import { expect, test } from "vitest";
import * as THREE from "three";
import { hasCeiling, hasRoof, setCeilingVisible, setRoofVisible } from "./roof";

const slab = (type: string, y: number) => {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(5, 5), new THREE.MeshBasicMaterial());
  m.rotation.x = Math.PI / 2;
  m.position.y = y;
  m.userData = { type };
  return m;
};
const model = (ceilingY: number) => {
  const g = new THREE.Group();
  g.add(slab("ceiling", ceilingY), slab("roof", 2.7), slab("wall", 0));
  g.updateMatrixWorld(true);
  return g;
};

test("the ceiling toggle is independent of the roof and lets the ceiling win the shared plane", () => {
  const g = model(2.7);
  const ceiling = g.children[0] as THREE.Mesh;
  expect(hasCeiling(g)).toBe(true);
  setRoofVisible(g, false);
  setCeilingVisible(g, true);
  expect(ceiling.visible).toBe(true);
  expect((ceiling.material as THREE.Material).polygonOffsetFactor).toBeLessThan(0);
  expect((g.children[1] as THREE.Mesh).visible).toBe(false);
  setCeilingVisible(g, false);
  setRoofVisible(g, true);
  expect(ceiling.visible).toBe(false);
  expect((g.children[1] as THREE.Mesh).visible).toBe(true);
});

test("the roof toggle hides and shows only roof meshes", () => {
  const g = model(2.4);
  expect(hasRoof(g)).toBe(true);
  setRoofVisible(g, false);
  const vis: Record<string, boolean> = {};
  g.traverse((o) => o.userData.type && (vis[o.userData.type] = o.visible));
  expect(vis).toEqual({ ceiling: true, roof: false, wall: true });
  setRoofVisible(g, true);
  expect(hasRoof(g)).toBe(true);
  expect(hasRoof(new THREE.Group())).toBe(false);
});

test("roof parts hide and show with the roof, and walls are untouched", () => {
  const g = model(2.4);
  for (const t of ["roof_part", "roof_part"]) g.add(slab(t, 2.8));
  setRoofVisible(g, false);
  expect(g.children.filter((c) => c.userData.type === "roof_part").every((c) => !c.visible)).toBe(true);
  expect(g.children.find((c) => c.userData.type === "wall")!.visible).toBe(true);
  setRoofVisible(g, true);
  expect(g.children.every((c) => c.visible)).toBe(true);
});

test("a terrace's own outside stair hides with the roof; a drawn stair stays", () => {
  const g = new THREE.Group();
  const own = slab("stair", 0);
  own.userData.roof_id = "roof-001";
  const drawn = slab("stair", 0);
  g.add(slab("roof", 2.7), own, drawn);
  setRoofVisible(g, false);
  expect([own.visible, drawn.visible]).toEqual([false, true]);
  setRoofVisible(g, true);
  expect(own.visible).toBe(true);
});
