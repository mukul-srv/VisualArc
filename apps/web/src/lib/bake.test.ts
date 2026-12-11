import * as THREE from "three";
import { afterEach, expect, test, vi } from "vitest";
import type { Piece } from "./furnish";
import { buildPiece } from "./furniture";
import { bakeItems, createBaker, exportGlb, exportGroup, sceneKey, selfLight, swapBake, type BakeHost, type BakeState, type Loaded } from "./bake";

const mesh = (x: number, type = "wall", opts: THREE.MeshStandardMaterialParameters = {}) => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial(opts));
  m.position.x = x;
  m.userData = { type, secret: "never exported" };
  return m;
};
const floor = () => {
  const root = new THREE.Group();
  const pivot = new THREE.Group();
  pivot.position.set(2, 0, 0);
  const leaf = mesh(0.5, "opening_part");
  pivot.add(leaf);
  root.add(mesh(0), mesh(4, "roof"), mesh(5, "ceiling"), mesh(6, "opening_part", { transparent: true, opacity: 0.3 }), pivot);
  return { root, pivot, leaf };
};
const keyOf = (root: THREE.Object3D, pivot: THREE.Object3D) => sceneKey(bakeItems(root, new Set([pivot])));

test("the scene is baked open-topped, without glass, relief or lids, with doors closed", () => {
  const { root, pivot } = floor();
  const cap = mesh(0);
  cap.userData = { cap: true };
  const relief = mesh(0);
  relief.userData = { relief: true };
  root.children[0].add(cap, relief);
  pivot.rotation.y = 1; // an open door
  const items = bakeItems(root, new Set([pivot]));
  expect(items).toHaveLength(2); // the wall and the door leaf
  const group = exportGroup(items);
  expect(group.children.map((c) => c.userData)).toEqual([{ bake: 0 }, { bake: 1 }]);
  const centres = group.children.map((c) => new THREE.Box3().setFromObject(c).getCenter(new THREE.Vector3()).toArray().map((n) => Math.round(n * 10) / 10));
  expect(centres.sort()).toEqual([[0, 0, 0], [2.5, 0, 0]]); // world coordinates, the leaf in its doorway
});

test("the key follows geometry, material and finish, not the view", async () => {
  const { root, pivot, leaf } = floor();
  const key = await keyOf(root, pivot);
  expect(key).toMatch(/^[0-9a-f]{64}$/);
  pivot.rotation.y = 1.2;
  root.position.y = 6; // exploded view
  root.visible = false;
  const m = leaf.material as THREE.MeshStandardMaterial;
  m.userData.orig = { opacity: 1 };
  m.opacity = 0.12; // ghosted
  m.side = THREE.DoubleSide; // cut
  expect(await keyOf(root, pivot)).toBe(key);

  const wall = root.children[0] as THREE.Mesh;
  const changes = [
    () => (wall.position.x += 0.01),
    () => (wall.material as THREE.MeshStandardMaterial).color.set("#8d857b"),
    () => ((wall.material as THREE.MeshStandardMaterial).map = Object.assign(new THREE.Texture(), { name: "carpet/color" })),
    () => ((wall.material as THREE.MeshStandardMaterial).alphaTest = 0.5),
    () => (wall.visible = false), // furniture switched off
  ];
  let last = key;
  for (const change of changes) {
    change();
    const next = await keyOf(root, pivot);
    expect(next).not.toBe(last);
    last = next;
  }
});

test("the side a material was made with is part of the key", async () => {
  const a = floor(), b = floor();
  ((b.root.children[0] as THREE.Mesh).material as THREE.Material).side = THREE.DoubleSide;
  expect(await keyOf(a.root, a.pivot)).not.toBe(await keyOf(b.root, b.pivot));
});

test("exporting leaves the live textures as they were", async () => {
  const live = Object.assign(new THREE.Texture(), { image: {} });
  const kept = Object.assign(new THREE.Texture(), { image: {}, userData: { mimeType: "image/webp" } });
  const group = new THREE.Group();
  for (const map of [live, live, kept]) group.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ map })));
  await exportGlb(group).catch(() => {}); // no canvas here: the export itself fails, the clean-up still runs
  expect(live.userData).toEqual({});
  expect(kept.userData).toEqual({ mimeType: "image/webp" });
});

const fakeBake = (n: number): Loaded => ({
  geometries: Array.from({ length: n }, () => new THREE.BoxGeometry()),
  day: { texture: new THREE.Texture(), scale: 2 },
  eve: { texture: new THREE.Texture(), scale: 1 },
});

test("swapping in a bake and back leaves the exact originals", () => {
  const { root, pivot } = floor();
  const items = bakeItems(root, new Set([pivot]));
  const before = items.map((i) => [i.mesh.geometry, i.mesh.material]);
  const bake = fakeBake(items.length);
  const undo = swapBake(items, bake, "day");
  const m = items[0].mesh.material as THREE.MeshStandardMaterial;
  expect([m.lightMap, m.lightMapIntensity, m.metalness]).toEqual([bake.day.texture, 2 * Math.PI, 0]);
  const faint = m.emissive.r;
  expect(faint).toBeCloseTo(0.06); // faces against a wall are not pure black
  selfLight(root, true);
  expect(m.emissive.r).toBe(faint); // already light mapped: left alone
  selfLight(root, false);
  undo();
  items.forEach((i, k) => {
    expect(i.mesh.geometry).toBe(before[k][0]);
    expect(i.mesh.material).toBe(before[k][1]);
  });
  const glass = root.children[3] as THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>;
  selfLight(root, true);
  expect(glass.material.emissive.r).toBeGreaterThan(0);
  selfLight(root, false);
  expect(glass.material.emissive.r).toBe(0);
  const ceiling = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshStandardMaterial()); // not in the bake: seen while walking
  ceiling.userData.type = "ceiling";
  root.add(ceiling);
  selfLight(root, true);
  expect(ceiling.material.emissive.r).toBeGreaterThan(0);
  selfLight(root, true, "eve");
  expect(ceiling.material.emissive.b).toBeLessThan(ceiling.material.emissive.r); // warm, like the evening walls
  selfLight(root, false);
  expect(ceiling.material.emissive.r).toBe(0);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const have = { enabled: true, can_bake: true, bake: { day_scale: 1, eve_scale: 1 } };

function setup(fetcher: () => Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn(fetcher));
  const scene = floor();
  const states: BakeState[] = [];
  let allowed = true;
  const host: BakeHost = {
    floors: () => [{ root: scene.root, generation: "g".repeat(32) }],
    doorPivots: () => new Set([scene.pivot]),
    allowed: () => allowed,
    around: (swap) => swap(),
    found: vi.fn(),
    state: (s) => states.push(s),
    share: null,
    load: async (_url, _scales, items) => fakeBake(items.length),
  };
  const wall = scene.root.children[0] as THREE.Mesh;
  const original = wall.material;
  return { baker: createBaker(host), host, root: scene.root, states, baked: () => wall.material !== original, allow: (v: boolean) => (allowed = v) };
}
const settle = () => new Promise((r) => setTimeout(r, 250));

test("a found bake is shown when the view allows it, per the chosen light", async () => {
  const t = setup(async () => reply(have));
  t.baker.changed();
  await settle();
  expect(t.baked()).toBe(true);
  expect(t.states.at(-1)).toMatchObject({ enabled: true, available: true });
  expect(t.host.found).toHaveBeenCalledTimes(1);
  t.allow(false); // rendering, measuring, roof on
  t.baker.sync();
  expect(t.baked()).toBe(false);
  t.allow(true);
  t.baker.sync();
  t.baker.off(); // entering or leaving a walk
  expect(t.baked()).toBe(false);
  t.baker.sync();
  expect(t.baked()).toBe(true);
  t.baker.setLight("live");
  expect(t.baked()).toBe(false);
  t.baker.setLight("eve");
  expect(t.baked()).toBe(true);
  t.baker.dispose();
  expect(t.baked()).toBe(false);
});

test("a late answer for a scene that changed or a model that closed is dropped", async () => {
  for (const end of ["stale", "dispose"] as const) {
    let answer: (r: Response) => void = () => {};
    const t = setup(() => new Promise((r) => (answer = r)));
    t.baker.changed();
    await settle();
    t.baker[end]();
    answer(reply(have));
    await settle();
    expect(t.baked()).toBe(false);
  }
});

test("a second look at the same scene joins the load in flight", async () => {
  const t = setup(async () => reply(have));
  let loads = 0;
  let finish: () => void = () => {};
  const bake = fakeBake(2);
  const freed = vi.spyOn(bake.day.texture, "dispose");
  t.host.load = () => {
    loads++;
    return new Promise((r) => (finish = () => r(bake)));
  };
  t.baker.changed();
  await settle();
  t.baker.changed();
  await settle();
  expect(loads).toBe(1);
  t.baker.dispose(); // closed while loading
  finish();
  await settle();
  expect(freed).toHaveBeenCalledTimes(1);
  expect(t.baked()).toBe(false);
});

test("who may bake comes from the server", async () => {
  for (const can_bake of [true, false]) {
    const t = setup(async () => reply({ enabled: true, can_bake, bake: null }));
    t.baker.changed();
    await settle();
    expect(t.states.at(-1)?.canBake).toBe(can_bake);
  }
});

test("no bake, feature off or an error status keeps the live light", async () => {
  for (const [body, status, enabled] of [[{ enabled: true, bake: null }, 200, true], [{ enabled: false, bake: null }, 200, false], [{ detail: "not found" }, 404, false]] as const) {
    const t = setup(async () => reply(body, status));
    t.baker.changed();
    await settle();
    expect(t.baked()).toBe(false);
    expect(t.states.at(-1)?.enabled ?? false).toBe(enabled);
  }
});

test("facade parts (skin, plinth) are baked like walls and change the key, so older bakes are never reused", async () => {
  const { root, pivot } = floor();
  const before = await keyOf(root, pivot);
  root.add(mesh(8, "facade_part"), mesh(9, "facade_part"));
  expect(bakeItems(root, new Set([pivot]))).toHaveLength(4); // wall, door leaf and the two parts
  expect(await keyOf(root, pivot)).not.toBe(before);
});

test("a bake no longer shown is freed once a newer one is, and the shown one is kept", async () => {
  const t = setup(async () => reply(have));
  const bakes = [fakeBake(2), fakeBake(2)];
  const freed = bakes.map((b) => vi.spyOn(b.day.texture, "dispose"));
  let n = 0;
  t.host.load = async () => bakes[n++];
  let generation = "a".repeat(32);
  t.host.floors = () => [{ root: t.root, generation }];
  t.baker.changed();
  await settle();
  expect(t.baked()).toBe(true);
  generation = "b".repeat(32); // the scene now has another bake
  t.baker.changed();
  await settle();
  expect(t.baked()).toBe(true);
  expect(freed[0]).toHaveBeenCalledTimes(1);
  expect(freed[1]).not.toHaveBeenCalled();
  t.baker.dispose();
});

test("furniture is part of the scene key: a moved, turned, swapped or deleted piece makes the bake stale", async () => {
  const piece: Piece = { id: "r-sofa-0", room: "r", kind: "sofa", x: 1000, y: 1000, rot: 0, w: 2100, d: 900, h: 800, source: "inferred" };
  const withPieces = async (...ps: Piece[]) => {
    const root = new THREE.Group();
    ps.forEach((p) => root.add(buildPiece(p, 0)));
    return sceneKey(bakeItems(root, new Set()));
  };
  const base = await withPieces(piece);
  const edits: Piece[] = [{ ...piece, x: 1500 }, { ...piece, rot: 1 }, { ...piece, kind: "armchair", w: 800, d: 800 }];
  for (const e of edits) expect(await withPieces(e)).not.toBe(base);
  expect(await withPieces()).not.toBe(base); // deleted
  expect(await withPieces(piece)).toBe(base); // the same edit list gives the same key
});
