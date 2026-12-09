import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import { moveWithCollision, WALK } from "./walk";
import { circlesOf, layoutOf } from "./site";
import { createSurroundings, exteriorDoors, WALL_HEIGHT } from "./surroundings";

const load = () => new THREE.Texture(); // no image decoding in node

// no DOM in the node test environment: a canvas stub is enough for the textures
beforeEach(() => {
  const ctx = { createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {}, fillRect() {}, createRadialGradient: () => ({ addColorStop() {} }) };
  vi.stubGlobal("document", { createElement: () => ({ width: 0, height: 0, getContext: () => ctx }), documentElement: { dataset: {} } });
});
afterEach(() => vi.unstubAllGlobals());

const input = { foot: { x0: 0, z0: -8, x1: 12, z1: 0 }, y: 0, doors: [{ x: 12, z: -2 }] };

test("off: nothing is built or added, colliders are empty", () => {
  const scene = new THREE.Scene();
  const s = createSurroundings(scene, load);
  s.update(input);
  s.light(1, false);
  s.theme();
  expect(scene.children).toHaveLength(0);
  expect(s.colliders()).toEqual([]);
  expect(s.isOn()).toBe(false);
});

test("on builds one group, with the wall as colliders; off frees it again", () => {
  const scene = new THREE.Scene();
  const s = createSurroundings(scene, load);
  s.update(input);
  s.set(true);
  expect(scene.children).toHaveLength(1);
  const l = layoutOf(input.foot, input.doors);
  expect(s.colliders().length).toBe(l.walls.length + 1 + circlesOf(l).length); // wall boxes, the closed gate, trunks and props
  expect(l.walls).toHaveLength(5); // four sides, a gate gap in one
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
  const s = createSurroundings(scene, load);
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
  const s = createSurroundings(scene, load);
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

const rects = (s: ReturnType<typeof createSurroundings>) => s.colliders().map((m) => m.matrixWorld.elements.join());

test("two builds of the same plot are identical (seeded, no Math.random); a changed footprint is not", () => {
  const build = (i = input) => {
    const scene = new THREE.Scene();
    const s = createSurroundings(scene, load);
    s.update(i);
    s.set(true);
    const mats: string[] = [];
    scene.traverse((o) => (o as THREE.InstancedMesh).isInstancedMesh && mats.push(Array.from((o as THREE.InstancedMesh).instanceMatrix.array).join()));
    return { mats, cols: rects(s) };
  };
  expect(build()).toEqual(build());
  expect(build().mats.length).toBeGreaterThan(6);
  expect(build({ ...input, foot: { ...input.foot, x1: 14 } })).not.toEqual(build());
});

test("Low builds a lighter garden than Medium and High, and switching rebuilds once", () => {
  const scene = new THREE.Scene();
  const s = createSurroundings(scene, load);
  s.update(input);
  s.set(true);
  s.light(1, false, "high");
  const high = s.stats();
  const first = scene.children[0];
  s.light(1, false, "medium");
  expect(scene.children[0]).toBe(first);
  s.light(1, false, "low");
  const low = s.stats();
  expect(scene.children[0]).not.toBe(first);
  expect(low.tris).toBeLessThan(high.tris * 0.5);
  expect(low.draws).toBeLessThanOrEqual(high.draws);
  expect(low.draws).toBeLessThan(40);
  expect(low.tris).toBeLessThan(30000);
});

test("the walker is stopped by a tree trunk, a prop, the wall and the closed gate, and stays in the plot", () => {
  const scene = new THREE.Scene();
  const s = createSurroundings(scene, load);
  s.update(input);
  s.set(true);
  const l = layoutOf(input.foot, input.doors);
  const walk = (from: [number, number], to: [number, number]) => {
    const pos = new THREE.Vector3(from[0], 0, from[1]);
    const d = new THREE.Vector2(to[0] - from[0], to[1] - from[1]);
    for (let i = 0; i < 12; i++) moveWithCollision(pos, d.clone().multiplyScalar(1 / 12), 0, s.colliders());
    return pos;
  };
  const tree = l.plants.find((p) => p.kind === "tree")!;
  // a tree: walk from inside the plot straight at its trunk; the walker is held on this side of it
  const dx = tree.x < (l.plot.x0 + l.plot.x1) / 2 ? 1 : -1;
  const a = walk([tree.x + dx * 1.5, tree.z], [tree.x - dx * 1.5, tree.z]);
  expect((a.x - tree.x) * dx).toBeGreaterThan(0);
  // a prop: the table circle
  const table = l.props.find((p) => p.kind === "table")!;
  const t = walk([table.x, table.z - 2], [table.x, table.z + 2]);
  expect(t.z).toBeLessThan(table.z);
  expect(t.z).toBeGreaterThan(table.z - 2);
  // the wall and the gate: nothing leaves the plot (gate at the east edge, on the path line)
  const west = walk([l.plot.x0 + 1, 0 - 4], [l.plot.x0 - 3, -4]);
  expect(west.x).toBeGreaterThanOrEqual(l.plot.x0);
  const gate = walk([l.plot.x1 - 2, -2], [l.plot.x1 + 3, -2]);
  expect(gate.x).toBeLessThan(l.plot.x1);
  expect(WALL_HEIGHT).toBeGreaterThan(WALK.probeHeights[1]); // the wall is taller than the low probes
});

test("style and theme change the tints without a crash; style rebuilds the garden", () => {
  const scene = new THREE.Scene();
  const s = createSurroundings(scene, load);
  s.update(input);
  s.set(true);
  const first = scene.children[0];
  s.style("warm");
  expect(scene.children[0]).toBe(first);
  s.style("dark");
  expect(scene.children[0]).not.toBe(first);
  s.theme();
  s.light(0.1, false, "high"); // evening: lamps glow
  s.light(0.1, true, "high");
});
