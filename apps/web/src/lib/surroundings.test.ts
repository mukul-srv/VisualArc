import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import { createSurroundings, exteriorDoors } from "./surroundings";

// no DOM in the node test environment: a canvas stub is enough for the textures
beforeEach(() => {
  const ctx = { createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {}, fillRect() {}, createRadialGradient: () => ({ addColorStop() {} }) };
  vi.stubGlobal("document", { createElement: () => ({ width: 0, height: 0, getContext: () => ctx }), documentElement: { dataset: {} } });
});
afterEach(() => vi.unstubAllGlobals());

const input = { foot: { x0: 0, z0: -8, x1: 12, z1: 0 }, y: 0, doors: [{ x: 12, z: -2 }] };

test("off: nothing is built or added, colliders are empty", () => {
  const scene = new THREE.Scene();
  const s = createSurroundings(scene);
  s.update(input);
  s.light(1, false);
  s.theme();
  expect(scene.children).toHaveLength(0);
  expect(s.colliders()).toEqual([]);
  expect(s.isOn()).toBe(false);
});

test("on builds one group, with the wall as colliders; off frees it again", () => {
  const scene = new THREE.Scene();
  const s = createSurroundings(scene);
  s.update(input);
  s.set(true);
  expect(scene.children).toHaveLength(1);
  expect(s.colliders().length).toBe(5); // four sides, a gate gap in one
  const geoms: THREE.BufferGeometry[] = [];
  scene.traverse((o) => (o as THREE.Mesh).geometry && geoms.push((o as THREE.Mesh).geometry));
  const spy = geoms.map((g) => vi.spyOn(g, "dispose"));
  s.set(false);
  expect(scene.children).toHaveLength(0);
  expect(s.colliders()).toEqual([]);
  expect(spy.every((f) => f.mock.calls.length > 0)).toBe(true);
});

test("an unchanged footprint is not rebuilt; a changed one is", () => {
  const scene = new THREE.Scene();
  const s = createSurroundings(scene);
  s.set(true);
  s.update(input);
  const first = scene.children[0];
  s.update({ ...input });
  s.light(0.5, true);
  expect(scene.children[0]).toBe(first);
  s.update({ ...input, foot: { ...input.foot, x1: 14 } });
  expect(scene.children[0]).not.toBe(first);
  expect(scene.children).toHaveLength(1);
});

test("unmount (dispose) frees everything", () => {
  const scene = new THREE.Scene();
  const s = createSurroundings(scene);
  s.update(input);
  s.set(true);
  s.dispose();
  expect(scene.children).toHaveLength(0);
  expect(s.colliders()).toEqual([]);
});

test("exterior doors: ground storey, exterior wall only, at the world position", () => {
  const root = new THREE.Group();
  root.position.set(1, 0, 2);
  for (const [id, role] of [["w1", "exterior"], ["w2", "interior"]]) {
    const w = new THREE.Mesh();
    w.userData = { type: "wall", id, role };
    root.add(w);
  }
  const door = (wall_id: string) => ({ opening: { wall_id, span: { start: [1000, 500] as [number, number], end: [2000, 500] as [number, number] } }, root });
  expect(exteriorDoors([root], [door("w1"), door("w2")])).toEqual([{ x: 2.5, z: 1.5 }]);
});
