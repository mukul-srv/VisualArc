import * as THREE from "three";
import { describe, expect, it, test } from "vitest";
import { openingFrame, pickElement, rayOpening, surfaceDistance } from "./pick";
import { describeElement, type ElementData, type OpeningData } from "./selection";

const diag = { span: { start: [0, 0], end: [1000, 1000] }, height: { value: 2100 }, sill_height: { value: 0 } } as unknown as OpeningData;
const axis = { span: { start: [0, 0], end: [1000, 0] }, height: { value: 2100 }, sill_height: { value: 0 } } as unknown as OpeningData;

test("an opening on a diagonal wall is a turned box: a ray across it hits, one beside it (inside its bounding box) misses", () => {
  const across = new THREE.Ray(new THREE.Vector3(-0.2, 1, -1.2), new THREE.Vector3(1, 0, 1).normalize()); // towards the middle
  expect(rayOpening(across, diag, 200, 0)).not.toBeNull();
  const beside = new THREE.Ray(new THREE.Vector3(0.5, 1, -0.1), new THREE.Vector3(1, 0, 0)); // plan (500..,100): far off the wall
  expect(rayOpening(beside, diag, 200, 0)).toBeNull();
  expect(openingFrame(diag, 200, 0).yaw).toBeCloseTo(Math.PI / 4);
});

test("axis-aligned openings are unchanged (no turn)", () => {
  expect(openingFrame(axis, 200, 0).yaw).toBe(0);
  const p = rayOpening(new THREE.Ray(new THREE.Vector3(0.5, 1, 1), new THREE.Vector3(0, 0, -1)), axis, 200, 0);
  expect(p).not.toBeNull();
});

test("the facade skin and plinth do not take the pick: the wall behind does, at its own face", () => {
  const wall = new THREE.Mesh(new THREE.BoxGeometry(4, 3, 0.2));
  wall.userData = { type: "wall", id: "wall-001" };
  const skin = new THREE.Mesh(new THREE.BoxGeometry(4, 3, 0.01));
  skin.position.z = 0.105; // 10 mm finish layer on the +z face
  skin.userData = { type: "facade_part", part: "skin", id: "wall-001-skin" };
  const plinth = new THREE.Mesh(new THREE.BoxGeometry(4, 0.45, 0.025));
  plinth.position.set(0, -1.275, 0.1125);
  plinth.userData = { type: "facade_part", part: "plinth", id: "plinth-001" };
  const root = new THREE.Group();
  root.add(wall, skin, plinth);
  root.updateMatrixWorld(true);
  for (const y of [0.5, -1.3]) {
    const p = pickElement(root, new THREE.Ray(new THREE.Vector3(0.3, y, 3), new THREE.Vector3(0, 0, -1)));
    expect(p?.mesh.userData.id).toBe("wall-001");
    expect(p?.point.z).toBeCloseTo(0.1, 6); // the wall face, so a measurement is of the wall, not of the finish
  }
});

test("a facade part is described calmly, as inferred and not drawn", () => {
  const d = describeElement({ id: "opening-003-canopy", type: "facade_part", part: "canopy", host_id: "opening-003", floor_id: "f1" } as ElementData);
  expect(d.title).toBe("Entrance canopy");
  expect(d.rows.find((r) => r.label === "Origin")?.provenance).toBe("inferred");
  expect(d.sources).toEqual([]);
});

test("a click may select a visible facade part (not the wall finish); a hidden one is passed through", () => {
  const wall = new THREE.Mesh(new THREE.BoxGeometry(4, 3, 0.2));
  wall.userData = { type: "wall", id: "wall-001" };
  const skin = new THREE.Mesh(new THREE.BoxGeometry(4, 3, 0.01));
  skin.position.z = 0.105;
  skin.userData = { type: "facade_part", part: "skin", id: "wall-001-skin" };
  const sill = new THREE.Mesh(new THREE.BoxGeometry(1, 0.04, 0.08));
  sill.position.set(0, 0, 0.14);
  sill.userData = { type: "facade_part", part: "sill", id: "opening-001-sill" };
  const root = new THREE.Group();
  root.add(wall, skin, sill);
  root.updateMatrixWorld(true);
  const at = (y: number) => new THREE.Ray(new THREE.Vector3(0.1, y, 3), new THREE.Vector3(0, 0, -1));
  expect(pickElement(root, at(0))?.mesh.userData.id).toBe("wall-001"); // default: measuring reads the wall
  expect(pickElement(root, at(0), { facade: true })?.mesh.userData.id).toBe("opening-001-sill");
  expect(pickElement(root, at(1), { facade: true })?.mesh.userData.id).toBe("wall-001"); // the finish never takes it
  sill.visible = false;
  expect(pickElement(root, at(0), { facade: true })?.mesh.userData.id).toBe("wall-001");
});

test("a facade part panel is short: kind, where, size, and why it was inferred behind a help text", () => {
  const sill = describeElement({ id: "opening-002-sill", type: "facade_part", part: "sill", host_id: "opening-002", floor_id: "floor-0" } as ElementData, { height: 0.04, projection: 0.08 });
  expect(sill.title).toBe("Window sill");
  expect(sill.rows.map((r) => [r.label, r.value])).toEqual([["Floor", "Ground floor"], ["On", "Window 2"], ["Height", "0.04 m"], ["Projection", "0.08 m"], ["Origin", "inferred"]]);
  const canopy = describeElement({ id: "opening-003-canopy", type: "facade_part", part: "canopy", host_id: "opening-003" } as ElementData, { height: 0.1, projection: 1.2 });
  expect(canopy.rows.find((r) => r.label === "Overhang")?.value).toBe("1.2 m");
  expect(canopy.rows.find((r) => r.label === "Origin")?.help).toMatch(/longest outside wall/);
  const plinth = describeElement({ id: "plinth-001", type: "facade_part", part: "plinth" } as ElementData, { height: 0.45 });
  expect(plinth.rows.map((r) => r.label)).toEqual(["Height", "Origin"]);
  expect(describeElement({ id: "wall-003-skin", type: "facade_part", part: "skin", host_id: "wall-003" } as ElementData).rows[0]).toEqual({ label: "On", value: "Wall 3" });
});

test("facade panel: no raw id, floors and doors in plain words, a floor's own name wins", () => {
  const d = describeElement({ id: "opening-001-canopy", type: "facade_part", part: "canopy", host_id: "opening-001", floor_id: "floor-2" } as ElementData, { height: 0.1 }, "Terrace");
  expect(d.quietId).toBe(true);
  expect(d.rows.slice(0, 2).map((r) => r.value)).toEqual(["Terrace", "Door 1"]);
  expect(describeElement({ id: "x", type: "facade_part", part: "plinth", floor_id: "floor-2" } as ElementData).rows[0].value).toBe("Floor 2");
  expect(describeElement({ id: "o", type: "facade_part", part: "lintel", host_id: "opening-004" } as ElementData).rows[0].value).toBe("Opening 4");
});

describe("surfaceDistance", () => {
  const wall = () => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(4, 3, 0.2), new THREE.MeshStandardMaterial({ side: THREE.DoubleSide }));
    m.position.y = 1.5;
    m.userData = { type: "wall" };
    m.updateMatrixWorld();
    return m;
  };
  const ray = (y: number) => new THREE.Ray(new THREE.Vector3(0, y, 5), new THREE.Vector3(0, 0, -1));

  it("stops at a wall, and not at what the cutaway removed", () => {
    const m = wall();
    expect(surfaceDistance([m], ray(2))).toBeCloseTo(4.9);
    m.material.clippingPlanes = [new THREE.Plane(new THREE.Vector3(0, -1, 0), 1.2)]; // cut at 1.2 m
    expect(surfaceDistance([m], ray(2))).toBe(Infinity);
    expect(surfaceDistance([m], ray(1))).toBeCloseTo(4.9);
  });
});
