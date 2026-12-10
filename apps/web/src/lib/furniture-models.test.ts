import * as THREE from "three";
import { expect, test, vi } from "vitest";
import index from "../../public/furniture/index.json";
import type { Piece } from "./furnish";
import { chooseModel, cloneModel, fitModel, hashId, Models, propsFor, type Entry } from "./furniture-models";
import { buildPiece, disposeFurniture, upgradePieces } from "./furniture";

const IDX = index as Entry[];
const sofa: Piece = { id: "living-sofa-1", room: "r", kind: "sofa", x: 0, y: 0, rot: 0, w: 2100, d: 900, h: 800, source: "inferred" };
const tpl = () => {
  const g = new THREE.Group();
  g.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial()));
  return g;
};

test("variant choice is deterministic and only picks models that fit", () => {
  const size = { w: 2.1, d: 0.9, h: 0.8 };
  const a = chooseModel(IDX, "sofa", "living-sofa-1", size);
  expect(a?.entry.kind).toBe("sofa");
  expect(chooseModel(IDX, "sofa", "living-sofa-1", size)?.entry.file).toBe(a?.entry.file);
  expect(new Set(["a", "b", "c", "d", "e", "f"].map((id) => chooseModel(IDX, "chair", id, { w: 0.45, d: 0.45, h: 0.85 })?.entry.file)).size).toBeGreaterThan(1);
  expect(hashId("x")).toBe(hashId("x"));
});

test("fit scales uniformly when close, stretches a little, and refuses far proportions", () => {
  expect(fitModel("sofa", { w: 2, d: 1, h: 1 }, { w: 2, d: 1, h: 1 })).toEqual({ sx: 1, sy: 1, sz: 1 });
  const near = fitModel("sofa", { w: 2, d: 1, h: 1 }, { w: 2.1, d: 0.95, h: 1 })!;
  expect(near.sx).toBe(near.sz); // within 18 percent: uniform, stays inside the slot
  const stretch = fitModel("sofa", { w: 2, d: 1, h: 1 }, { w: 2.4, d: 1, h: 1 })!;
  expect(stretch.sx).toBeCloseTo(1.2);
  expect(stretch.sz).toBeCloseTo(1);
  expect(fitModel("coffee-table", { w: 1.3, d: 1.3, h: 0.5 }, { w: 1.1, d: 0.6, h: 0.4 })).toBeNull(); // a round table is not a long one
  expect(fitModel("sofa", { w: 2, d: 1, h: 3 }, { w: 2, d: 1, h: 0.5 })).toBeNull(); // far too tall
  expect(fitModel("plant", { w: 0.7, d: 0.7, h: 0.84 }, { w: 0.4, d: 0.4, h: 1.2 })?.sx).toBeCloseTo(0.8); // free-standing: footprint capped
});

test("props stay inside the surface and are seeded", () => {
  const p = propsFor("console", "hall-console-1", 1.0, 0.35, IDX);
  expect(p.length).toBeGreaterThan(0);
  for (const q of p) {
    expect(Math.abs(q.x) + (q.entry.w * q.scale) / 2).toBeLessThanOrEqual(0.5);
    expect((q.entry.d * q.scale) / 2).toBeLessThanOrEqual(0.175);
  }
  expect(propsFor("console", "hall-console-1", 1.0, 0.35, IDX)).toEqual(p);
  expect(propsFor("sofa", "x", 2, 1, IDX)).toEqual([]);
  expect(propsFor("console", "x", 1, 0.35, null)).toEqual([]);
});

test("a missing index or file leaves the parametric piece", async () => {
  const g = buildPiece(sofa, 0);
  const n = g.children.length;
  await upgradePieces([[sofa, g]], null, new Models(async () => tpl()));
  expect(g.children.length).toBe(n);
  await upgradePieces([[sofa, g]], IDX, new Models(async () => null));
  expect(g.children.length).toBe(n);
  await upgradePieces([[sofa, g]], IDX, new Models(async () => Promise.reject(new Error("404"))));
  expect(g.children.length).toBe(n);
});

test("a model replaces the boxes; teardown frees it, even when it arrives late", async () => {
  const g = buildPiece(sofa, 0);
  const models = new Models(async () => tpl());
  await upgradePieces([[sofa, g]], IDX, models);
  expect(g.children.length).toBe(1);
  expect(g.children[0].userData.model).toBe(true);
  const mesh = g.children[0].children[0].children[0] as THREE.Mesh;
  expect(mesh.userData.decor).toBe(true);
  expect(mesh.castShadow).toBe(true);
  const root = new THREE.Group();
  root.add(g);
  root.userData.models = models;
  let freed = 0;
  const geo = (await models.get(IDX.find((e) => e.kind === "sofa")!.file))!.children[0] as THREE.Mesh;
  geo.geometry.addEventListener("dispose", () => freed++);
  disposeFurniture(root);
  expect(freed).toBe(1);
  expect(models.dead).toBe(true);
  let late = 0;
  const m2 = new Models(async () => {
    const t = tpl();
    (t.children[0] as THREE.Mesh).geometry.addEventListener("dispose", () => late++);
    return t;
  });
  const pending = m2.get("sofa-1.glb");
  m2.dispose();
  expect(await pending).toBeNull();
  expect(late).toBe(1);
});

test("clones own their materials so ghosting one floor leaves the others", () => {
  const t = tpl();
  const a = cloneModel(t, { sx: 1, sy: 1, sz: 1 }), b = cloneModel(t, { sx: 1, sy: 1, sz: 1 });
  expect((a.children[0].children[0] as THREE.Mesh).material).not.toBe((b.children[0].children[0] as THREE.Mesh).material);
  expect((a.children[0].children[0] as THREE.Mesh).geometry).toBe((t.children[0] as THREE.Mesh).geometry);
});

test("a fitted model is never taller than its slot (the slot is cut to the walls)", () => {
  for (const [e, p] of [[{ w: 1, d: 1, h: 1 }, { w: 1, d: 1, h: 0.7 }], [{ w: 0.6, d: 0.6, h: 0.9 }, { w: 0.9, d: 0.9, h: 0.75 }]] as const) {
    const f = fitModel("counter", e, p)!;
    expect(f).not.toBeNull();
    expect(e.h * f.sy).toBeLessThanOrEqual(p.h + 1e-9);
  }
  for (const e of IDX) for (const hh of [0.4, 0.8, 1.2, 2.4]) {
    const f = fitModel(e.kind, e, { w: e.w * 1.1, d: e.d * 0.95, h: hh });
    if (f) expect(e.h * f.sy, `${e.file} ${hh}`).toBeLessThanOrEqual(hh + 1e-9);
  }
});

test("a failed load is not cached and warns once; a later try can succeed", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  let fail = true;
  const m = new Models(async () => { if (fail) throw new Error("net"); return new THREE.Group(); });
  expect(await m.get("x.glb")).toBeNull();
  expect(await m.get("x.glb")).toBeNull();
  expect(warn).toHaveBeenCalledTimes(1);
  fail = false;
  expect(await m.get("x.glb")).toBeInstanceOf(THREE.Group);
  warn.mockRestore();
});
