import * as THREE from "three";
import { expect, test } from "vitest";
import { buildFloorFinishes, COVERINGS, defaultMaterials, floorFinish, paintRoof, paintStaged, ROOF_MATERIALS, STYLES, tint, userChoseFloor } from "./finishes";
import { LIBRARY } from "./material-library";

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

test("walls default to the style material except where the user chose, whose entry is kept", () => {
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

test("every style uses library sets only", () => {
  for (const s of Object.values(STYLES))
    for (const id of [...Object.values(s.floor), s.wall.material]) expect(LIBRARY.some((m) => m.id === id), id).toBe(true);
});

test("tint and ceiling colour follow the style, spare the user's choice, and come off again", () => {
  const g = new THREE.Group();
  const plain = mesh("wall", "w1"), own = mesh("wall", "w2"), ceiling = mesh("ceiling", "c1");
  for (const w of [plain, own]) w.userData.appliedMaterial = w.material;
  (ceiling.material as THREE.MeshBasicMaterial).color.set("#123456");
  g.add(plain, own, ceiling);
  const hex = (m: THREE.Mesh) => "#" + (m.material as THREE.MeshBasicMaterial).color.getHexString();
  paintStaged(g, "L0", { "L0/w2": "brick" }, "dark");
  expect([hex(plain), hex(own), hex(ceiling)]).toEqual([STYLES.dark.wall.tint, "#ffffff", STYLES.dark.ceiling]);
  paintStaged(g, "L0", {}, null);
  expect([hex(plain), hex(ceiling)]).toEqual(["#ffffff", "#123456"]);
});

test("staged exterior walls get the warmer tint; the user's own material keeps its colour", () => {
  const g = new THREE.Group();
  const [out, inner, own] = ["w1", "w2", "w3"].map((id) => mesh("wall", id));
  for (const [w, name] of [[out, "wall_exterior"], [inner, "wall_interior"], [own, "wall_exterior"]] as const) {
    w.userData.originalMaterial = new THREE.MeshStandardMaterial({ name });
    w.userData.appliedMaterial = w.material;
    g.add(w);
  }
  paintStaged(g, "L0", { "L0/w3": "brick" }, "warm");
  const hex = (m: THREE.Mesh) => "#" + (m.material as THREE.MeshBasicMaterial).color.getHexString();
  expect(hex(out)).toBe(STYLES.warm.wall.exterior);
  expect(hex(inner)).toBe(STYLES.warm.wall.tint);
  expect(hex(own)).toBe("#ffffff");
});

test("every style colours every roof material; paintRoof sets, restores, and leaves other meshes alone", () => {
  for (const s of Object.values(STYLES)) expect(["roof", "roof_ridge", ...Object.keys(s.roof)].sort()).toEqual([...ROOF_MATERIALS].sort()); // those two: COVERINGS
  const mk = (type: string, name: string) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial({ name, color: "#123456" }));
    m.userData = { type };
    return m;
  };
  const g = new THREE.Group();
  const [surface, fascia, gutter, wall] = [mk("roof", "roof"), mk("roof_part", "roof_fascia"), mk("roof_part", "roof_gutter"), mk("wall", "wall_exterior")];
  g.add(surface, fascia, gutter, wall);
  paintRoof(g, "dark");
  const hex = (m: THREE.Mesh) => "#" + (m.material as THREE.MeshStandardMaterial).color.getHexString();
  expect(hex(surface)).toBe(COVERINGS.tile.colour.dark);
  expect(hex(fascia)).toBe(STYLES.dark.roof.roof_fascia);
  expect((gutter.material as THREE.MeshStandardMaterial).metalness).toBeGreaterThan(0);
  expect(hex(wall)).toBe("#123456");
  paintRoof(g, null);
  expect(hex(surface)).toBe("#123456");
  expect((gutter.material as THREE.MeshStandardMaterial).metalness).toBe(0);
});

test("paintRoof lays the roof's own covering on it only when textures are given, and removes it", () => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial({ name: "roof" }));
  m.userData = { type: "roof", covering: "slate" };
  const g = new THREE.Group();
  g.add(m);
  const ids: string[] = [];
  const tex = (d: { id: string }) => (ids.push(d.id), { map: new THREE.Texture() });
  paintRoof(g, "warm", tex);
  m.userData.covering = "metal";
  paintRoof(g, "light", tex);
  m.userData.covering = undefined; // a model from before coverings were recorded
  paintRoof(g, "warm", tex);
  expect(ids).toEqual(["roof-slate", "roof-metal", "roof-tile"]);
  const mat = m.material as THREE.MeshStandardMaterial;
  expect(mat.map).not.toBeNull();
  expect(mat.metalness).toBeLessThan(0.5);
  paintRoof(g, null, tex);
  expect(mat.map).toBeNull();
});

test("every covering reaches its colour through its set's mean in every style, within what glTF can store", () => {
  for (const { set, colour } of Object.values(COVERINGS)) {
    const mean = LIBRARY.find((d) => d.id === set)?.mean;
    expect(mean).toBeTruthy();
    for (const c of Object.values(colour)) {
      const [f, m, want] = [tint(c, mean), new THREE.Color(mean), new THREE.Color(c)];
      for (const k of ["r", "g", "b"] as const) {
        expect(f[k]).toBeLessThanOrEqual(1);
        expect(f[k] * m[k]).toBeCloseTo(want[k], 1);
      }
    }
  }
});

test("ridge caps follow the slope's covering, darker", () => {
  const mk = (type: string, name: string, extra = {}) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial({ name }));
    m.userData = { type, ...extra };
    return m;
  };
  const g = new THREE.Group();
  const [ridge, roof] = [mk("roof_part", "roof_ridge"), mk("roof", "roof", { covering: "metal" })];
  g.add(ridge, roof);
  paintRoof(g, "light");
  const [a, b] = [ridge, roof].map((m) => (m.material as THREE.MeshStandardMaterial).color);
  expect(a.g).toBeLessThan(b.g);
  expect(a.g / b.g).toBeCloseTo(0.82, 2);
});
