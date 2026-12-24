import * as THREE from "three";
import { expect, test, vi } from "vitest";
import { disposeModel } from "./dispose-model";
import { doorLook, dressDoors, setDoorLook } from "./door-decor";
import { buildDoors } from "./doors";
import type { Pt } from "./furnish";
import type { OpeningData } from "./selection";

const room = (name: string, y = 100) => ({ id: name, name, polygon: [[0, y], [8000, y], [8000, y + 4000], [0, y + 4000]] as Pt[] });
const door = (width: number, extra: object = {}) => ({ id: "d", kind: "door", wall_id: "w", span: { start: [1000, 0], end: [1000 + width, 0] }, ...extra }) as unknown as OpeningData;
const floor = (...rooms: ReturnType<typeof room>[]) => ({ rooms, walls: [{ id: "w", thickness: { value: 200 } }] });
/** A floor root with one leaf, baked in place as the engine writes it. */
function model(o: OpeningData, width: number) {
  const root = new THREE.Group();
  const leaf = new THREE.Mesh(new THREE.BoxGeometry(width / 1000, 2.05, 0.04).translate((1000 + width / 2) / 1000, 1.025, 0), new THREE.MeshStandardMaterial());
  leaf.userData = { type: "opening_part", part: "leaf", id: "d-leaf", opening: o };
  root.add(leaf);
  return { root, leaf };
}
const swing = { hinge: "start", opens_toward: "+y", source: {} };

test("the look follows what the drawing says: hinged, wide outside, wide inside, garage", () => {
  expect(doorLook(door(900), floor(room("Hall")))).toBe("panel");
  expect(doorLook(door(2400), floor(room("Living")))).toBe("glazed");
  expect(doorLook(door(2400), floor(room("Living"), room("Study", -4100)))).toBe("sashes");
  expect(doorLook(door(2400), floor(room("Garage")))).toBe("sectional");
});

test("the relief lies on the leaf, never past its edges, and cannot be picked", () => {
  for (const [w, name] of [[900, "Hall"], [2400, "Living"], [2400, "Garage"]] as const) {
    const { root, leaf } = model(door(w), w);
    dressDoors(root, floor(room(name)));
    dressDoors(root, floor(room(name)));
    expect(leaf.children.length).toBeGreaterThan(0);
    const n = leaf.children.length;
    dressDoors(root, floor(room(name)));
    expect(leaf.children).toHaveLength(n);
    const own = new THREE.Box3().setFromBufferAttribute(leaf.geometry.getAttribute("position") as THREE.BufferAttribute);
    for (const c of leaf.children as THREE.Mesh[]) {
      const b = new THREE.Box3().setFromBufferAttribute(c.geometry.getAttribute("position") as THREE.BufferAttribute);
      expect(b.min.x).toBeGreaterThan(own.min.x - 1e-4);
      expect(b.max.x).toBeLessThan(own.max.x + 1e-4);
      expect(b.min.y).toBeGreaterThan(own.min.y - 1e-4);
      expect(b.max.y).toBeLessThan(own.max.y + 1e-4);
      expect(b.max.z).toBeLessThan(own.max.z + 0.08);
      expect(c.userData.decor).toBe(true);
      const hits: THREE.Intersection[] = [];
      c.raycast(new THREE.Raycaster(new THREE.Vector3(1.5, 1, 5), new THREE.Vector3(0, 0, -1)), hits);
      expect(hits).toEqual([]);
    }
  }
});

test("the lever is at the free edge and swings with the leaf", () => {
  const { root, leaf } = model(door(900, { swing }), 900);
  const [d] = buildDoors(root);
  expect(d).toBeDefined();
  dressDoors(root, floor(room("Hall")));
  const lever = () => new THREE.Box3().setFromObject(leaf.children.at(-1)!);
  root.updateMatrixWorld(true);
  expect(lever().min.x).toBeGreaterThan(1.6); // hinge at 1.0, free edge at 1.9
  d.pivot.rotation.y = d.hinge.angle;
  root.updateMatrixWorld(true);
  expect(lever().max.x).toBeLessThan(1.2);
});

test("Accuracy shows the plain leaf; a material the user chose stays and the panels follow it", () => {
  const { root, leaf } = model(door(2400), 2400);
  const plain = leaf.material;
  dressDoors(root, floor(room("Living")));
  setDoorLook(root, true);
  expect(leaf.material).not.toBe(plain);
  expect(leaf.material.transparent).toBe(true);
  setDoorLook(root, false);
  expect(leaf.material).toBe(plain);
  expect(leaf.children.every((c) => !c.visible)).toBe(true);
  const oak = new THREE.MeshStandardMaterial();
  leaf.material = oak;
  setDoorLook(root, true);
  expect(leaf.material).toBe(oak);
  const p = model(door(900), 900);
  dressDoors(p.root, floor(room("Hall")));
  p.leaf.material = oak;
  setDoorLook(p.root, true);
  expect((p.leaf.children[0] as THREE.Mesh).material).toBe(oak);
});

test("a glazed door the user gave a solid material casts its shadow again, and unloading frees both swapped looks", () => {
  const { root, leaf } = model(door(2400), 2400);
  dressDoors(root, floor(room("Living")));
  setDoorLook(root, true);
  expect(leaf.castShadow).toBe(false);
  const freed = [leaf.userData.plain, leaf.userData.glazed].map((m: THREE.Material) => vi.spyOn(m, "dispose"));
  leaf.material = new THREE.MeshStandardMaterial();
  setDoorLook(root, true);
  expect(leaf.castShadow).toBe(true);
  disposeModel(root);
  for (const f of freed) expect(f).toHaveBeenCalled();
});
