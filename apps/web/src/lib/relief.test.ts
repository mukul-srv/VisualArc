import * as THREE from "three";
import { expect, test } from "vitest";
import { addEdges, footprint, setReliefVisible } from "./relief";

const box = (type: string, x: number, w: number) => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, 3, 0.2).translate(x + w / 2, 1.5, 0));
  m.userData.type = type;
  return m;
};

test("the seam between two wall pieces gets no edge; outer corners keep theirs", () => {
  const root = new THREE.Group().add(box("wall", 0, 2), box("junction", 2, 0.2));
  addEdges(root);
  const lines = root.children.find((c) => (c as THREE.LineSegments).isLineSegments) as THREE.LineSegments;
  const p = lines.geometry.getAttribute("position");
  const xs = Array.from({ length: p.count / 2 }, (_, i) => [p.getX(2 * i), p.getX(2 * i + 1)]);
  expect(xs.some(([a, b]) => a === 2 && b === 2)).toBe(false);
  expect(xs.some(([a, b]) => a === 0 && b === 0)).toBe(true);
  // decor is never picked and can be switched off for the measured look
  expect(new THREE.Raycaster(new THREE.Vector3(0, 1.5, 5), new THREE.Vector3(0, 0, -1)).intersectObject(lines)).toEqual([]);
  const staged = new THREE.Group(); // someone else's decor: its own switch rules it, not this one
  staged.userData.decor = true;
  root.add(staged);
  setReliefVisible(root, false);
  expect(lines.visible).toBe(false);
  expect(staged.visible).toBe(true);
  expect(root.children[0].visible).toBe(true);
});

test("the footprint is the plan outline of the meshes, wound one way", () => {
  const tris = footprint([box("wall", 0, 2)]);
  const area = (t: [number, number][]) => ((t[1][0] - t[0][0]) * (t[2][1] - t[0][1]) - (t[2][0] - t[0][0]) * (t[1][1] - t[0][1])) / 2;
  expect(tris.every((t) => area(t) > 0)).toBe(true);
  expect(tris.reduce((s, t) => s + area(t), 0)).toBeCloseTo(0.8); // top and bottom faces of 2 x 0.2
});
