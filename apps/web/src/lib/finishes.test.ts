import * as THREE from "three";
import { expect, test } from "vitest";
import { buildFloorFinishes, defaultMaterials, floorFinish, userChoseFloor } from "./finishes";

const mesh = (type: string, id: string) => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial());
  m.userData = { type, id };
  return m;
};

test("floors follow the room's own label; unknown names get none", () => {
  expect(floorFinish("Master Bedroom")).toBe("carpet");
  expect(floorFinish("Living / Dining")).toBe("wood-floor-oak");
  expect(floorFinish("Study")).toBe("wood-floor-oak");
  expect(floorFinish("Entry")).toBe("marble");
  expect(floorFinish("Kitchen")).toBe("travertine");
  expect(floorFinish("WC")).toBe("tile-white");
  expect(floorFinish("Room 3")).toBeNull();
});

test("walls default to plaster except where the user chose, whose entry is kept", () => {
  const g = new THREE.Group();
  g.add(mesh("wall", "w1"), mesh("wall", "w2"), mesh("floor_boundary", "f1"));
  const out = defaultMaterials(g, "L0", { "L0/w2": "brick" });
  expect(out).toEqual({ "L0/w1": "plaster", "L0/w2": "brick" });
  expect(userChoseFloor(g, "L0", {})).toBe(false);
  expect(userChoseFloor(g, "L0", { "L0/f1": "concrete" })).toBe(true);
});

test("one decal per named room, flat on the floor, unnamed rooms left alone", () => {
  const sq = (x: number): [number, number][] => [[x, 0], [x + 3000, 0], [x + 3000, 3000], [x, 3000]];
  const f = { rooms: [{ id: "a", name: "Kitchen", polygon: sq(0) }, { id: "b", name: "Room 3", polygon: sq(4000) }, { id: "c", name: "Bedroom", polygon: sq(8000) }], openings: [] };
  const { group, count } = buildFloorFinishes(f, 0.1, () => ({}));
  expect(count).toBe(2);
  const box = new THREE.Box3().setFromObject(group);
  expect(box.min.y).toBeCloseTo(0.102);
  expect(box.max.y).toBeCloseTo(0.102); // laid flat
  expect(box.min.z).toBeCloseTo(-3); // plan y is three -z
  expect(group.children.every((m) => m.userData.decor)).toBe(true);
});
