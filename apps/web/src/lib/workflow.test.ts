// T19: integrated workflow against a REAL uvicorn process, using the web app's own
// API client and the same GLTFLoader the viewer uses. Unit tests cover the pieces
// (parsing, validation, geometry); this covers that they work together over HTTP:
// upload -> preflight -> blocked generation -> generation -> artifacts -> viewer load.
// shortcut: no browser/WebGL rendering (needs an unapproved dependency such as
// Playwright); the viewer step is GLTFLoader on the served bytes. Rendering is MC-6.
import { execSync, spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterAll, beforeAll, expect, test, vi } from "vitest";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { generateJob } from "./jobs";

/** Box of the building itself: the facade parts (plinth, sills, canopy) stand outside it. */
const buildingBox = (root: THREE.Object3D) => {
  const box = new THREE.Box3();
  root.traverse((o) => {
    if (o instanceof THREE.Mesh && o.userData.type !== "facade_part") box.expandByObject(o);
  });
  return box;
};

const root = path.resolve(__dirname, "../../../..");
const ORIGIN = "http://localhost:3000";
let server: ChildProcess;
let base: string;
vi.setConfig({ testTimeout: 60_000 }); // every test here starts real parser processes

let api: typeof import("./api");
let afterAllRestore = () => {};
let dataDir = "";

const freePort = () =>
  new Promise<number>((resolve) => {
    const s = createServer().listen(0, "127.0.0.1", () => {
      const { port } = s.address() as { port: number };
      s.close(() => resolve(port));
    });
  });

const fixture = (name: string) =>
  new Blob([readFileSync(path.join(root, "fixtures/input", name))]);

async function loadGlb(url: string) {
  const res = await fetch(url, { headers: { Origin: ORIGIN } });
  expect(res.status).toBe(200);
  expect(res.headers.get("access-control-allow-origin")).toBe(ORIGIN);
  return new GLTFLoader().parseAsync(await res.arrayBuffer(), "");
}

beforeAll(async () => {
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  api = await import("./api");
  // The app calls same-origin `/api/*` (Next rewrites to the API) and the browser keeps the
  // session cookie. Emulate both here: prefix relative URLs with the test server and carry
  // the cookie by hand.
  // never touch the dev database `visual_arc`: the spawned API writes users, projects and sessions
  const dbUrl = process.env.DATABASE_URL;
  if (!dbUrl || /\/visual_arc(\?|$)/.test(dbUrl))
    throw new Error("workflow.test.ts writes to Postgres: set DATABASE_URL to a scratch database (not `visual_arc`), e.g. postgresql+psycopg://visual_arc:visual_arc@127.0.0.1:5432/visual_arc_agent");
  const realFetch = globalThis.fetch;
  let cookie = "";
  globalThis.fetch = (async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = typeof input === "string" && input.startsWith("/") ? base + input : input;
    const headers = new Headers(init.headers);
    if (cookie) headers.set("Cookie", cookie);
    const res = await realFetch(url, { ...init, headers });
    const set = res.headers.getSetCookie().find((c) => c.startsWith("session="));
    if (set) cookie = set.split(";")[0];
    return res;
  }) as typeof fetch;
  afterAllRestore = () => (globalThis.fetch = realFetch);
  dataDir = mkdtempSync(path.join(tmpdir(), "wf-"));
  server = spawn("uv", ["run", "uvicorn", "api.main:app", "--port", String(port)], {
    cwd: path.join(root, "services/api"),
    env: { ...process.env, API_SKIP_DOTENV: "1", REQUIRE_EMAIL_VERIFICATION: "0", API_DATA_DIR: dataDir },
    stdio: "ignore",
  });
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(`${base}/health`)).ok) break;
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  if (!(await fetch(`${base}/health`).catch(() => null))?.ok) throw new Error("API did not start");
  const auth = await import("./auth");
  const reg = await auth.register(`wf-${Date.now()}@example.com`, "workflow test password", "Workflow", true);
  if (!reg.ok) throw new Error(reg.message);
}, 60_000);

afterAll(() => {
  afterAllRestore();
  // uv spawns the real server as a child; on Windows kill the whole tree
  if (server?.pid) {
    if (process.platform === "win32") execSync(`taskkill /pid ${server.pid} /T /F`, { stdio: "ignore" });
    else server.kill();
  }
  if (dataDir) rmSync(dataDir, { recursive: true, force: true, maxRetries: 5 });
});

test("success path: openings fixture -> viewer-loadable GLB with metadata", async () => {
  const up = await api.uploadDxf(fixture("fixture_openings.dxf"));
  if (!up.ok) throw new Error(up.message);
  expect(up.needs).toEqual([]); // heights are defaulted (tagged), never asked

  // blocked first: structured issues reach the web client intact (units still cannot be defaulted)
  const blocked = await generateJob({ upload_id: up.upload_id, units: "cm" }, undefined, fetch, 50);
  expect(blocked).toMatchObject({ ok: false, kind: "blocked" });
  expect(!blocked.ok && blocked.issues.map((i) => i.code)).toContain("units_conflict");

  const presets = await api.getPresets();
  expect(presets.ok && presets.presets.commercial.wall_height).toBe(3000);
  const assumed = await generateJob({ upload_id: up.upload_id, building_type: "commercial" }, undefined, fetch, 50);
  expect(assumed.ok && assumed.issues.map((i) => i.code)).toEqual(expect.arrayContaining(["wall_height_defaulted", "ceiling_height_defaulted"]));

  const gen = await generateJob({ upload_id: up.upload_id, wall_height: 3000, ceiling_height: 3000 }, undefined, fetch, 50);
  if (!gen.ok) throw new Error(gen.message);
  expect(api.isGenerationId(gen.generation_id)).toBe(true);

  const gltf = await loadGlb(api.glbUrl(gen.generation_id));
  const size = buildingBox(gltf.scene).getSize(new THREE.Vector3()); // without the facade parts (plinth, sills, canopy)
  // the default gable roof (30 deg): 300 mm verge along the ridge, 500 mm eaves across it, a ridge of 4.0 / 2 x tan 30 deg
  // above the eaves plane, 150 mm of roof edge under it, a 45 mm ridge cap and a 120 mm gutter along each eave (settings.py roof_*)
  expect(size.x).toBeCloseTo(9.6 + 0.6, 3);
  expect(size.y).toBeCloseTo(0.2 + 3.0 + 0.15 + 2.0 * Math.tan(Math.PI / 6) + 0.045, 3); // slab + walls + roof
  expect(size.z).toBeCloseTo(4.0 + 1.0 + 0.24, 3);

  // opening metadata made it through API -> GLB -> three.js userData
  let openings = 0;
  gltf.scene.traverse((o) => {
    const list = o.userData.openings as unknown[] | undefined;
    if (list) openings += list.length;
  });
  expect(openings).toBe(7);

  // the other artifacts are retrievable; unknown ones are not
  const report = await fetch(`${base}/api/v1/generations/${gen.generation_id}/artifacts/report`);
  expect(await report.text()).toContain("# Verification report");
  expect((await fetch(`${base}/api/v1/generations/${gen.generation_id}/artifacts/secret`)).status).toBe(404);
});

test("review: a draft stores nothing and reports blocking issues; accept generates", async () => {
  const jobs = await import("./jobs");
  const up = await api.uploadDxf(fixture("fixture_openings.dxf"));
  if (!up.ok) throw new Error(up.message);
  const recent = async () => { const r = await fetch("/api/v1/generations/recent"); return (await r.json()) as unknown[]; };
  const before = (await recent()).length;
  // blocked draft still succeeds as a job and carries the issues
  const blocked = await jobs.draftJob(up.upload_id, { units: "cm" }, undefined, fetch, 50);
  if (!blocked.ok) throw new Error(blocked.message);
  expect(blocked.blocking).toBe(true);
  expect(blocked.floors[0].issues.map((i) => i.code)).toContain("units_conflict");
  const draft = await jobs.draftJob(up.upload_id, { building_type: "commercial" }, undefined, fetch, 50);
  if (!draft.ok) throw new Error(draft.message);
  expect(draft.blocking).toBe(false);
  expect(draft.floors[0].stats?.walls).toBeGreaterThan(0);
  expect(draft.floors[0].overlay?.model.walls.length).toBeGreaterThan(0);
  expect((await recent()).length).toBe(before); // nothing stored
  const accepted = await jobs.generateJob({ upload_id: up.upload_id, building_type: "commercial" }, undefined, fetch, 50);
  expect(accepted.ok).toBe(true);
  expect((await recent()).length).toBe(before + 1);
});

test("plan editing: the overlay feeds the editor model, a saved edit is replayed, a blocking edit saves nothing", async () => {
  const jobs = await import("./jobs");
  const overlay = await import("./overlay");
  const edit = await import("./plan-edit");
  const created = await api.createProject("Edit plan");
  if (!created.ok) throw new Error(created.message);
  const pid = (created as unknown as { project_id: string }).project_id;
  const up = await api.uploadDxf(fixture("fixture_openings.dxf"));
  if (!up.ok) throw new Error(up.message);
  const add = await jobs.addFloorJob(pid, { upload_id: up.upload_id, floor_name: "G", elevation: 0, wall_height: 3000, ceiling_height: 3000 });
  if (!add.ok) throw new Error(add.message);
  const fid = (add.floor as { id: string }).id;
  const load = async () => {
    const r = await overlay.getPlanOverlay(pid, fid);
    if (!r.ok) throw new Error(r.message);
    return r.overlay;
  };
  const model = edit.toEditModel(await load());
  expect(model?.openings.length).toBeGreaterThan(0);
  const o = model!.openings[0];
  // a blocking edit (a new wall as far from its neighbour as that is thick) is a failed job with issues, and nothing is stored
  const near = model!.walls.find((w) => w.id === o.wall_id)!;
  const beside = near.start[1] + 2 * near.thickness;
  const bad = await jobs.saveEditsJob(pid, fid, [edit.addWallOp("e1", [near.start[0], beside], [near.end[0], beside], near.thickness)!], undefined, fetch, 100);
  expect(bad).toMatchObject({ ok: false, kind: "blocked" });
  expect((await load()).edits).toEqual([]);
  // a dragged window taller than its wall is built to fit under the wall top, and the save says so
  const host = model!.walls.find((w) => w.id === o.wall_id)!;
  const free = (h: number) => edit.dragOpeningOp("e1", host, "window", [host.start[0] + 1700, host.start[1]], [host.start[0] + 2900, host.start[1]], model!.openings, { height: h, sill_height: 900 })!;
  const tall = await jobs.saveEditsJob(pid, fid, [free(3500)], undefined, fetch, 100);
  expect(tall.ok).toBe(true);
  const built = (await load()).model.openings.find((x) => x.handles?.[0] === "e1");
  expect([built?.sill, built?.height]).toEqual([900, 2100]);
  // removing an opening is saved, replayed and visible in the next overlay
  const ok = await jobs.saveEditsJob(pid, fid, [edit.removeOpeningOp("e1", o)], undefined, fetch, 100);
  expect(ok.ok).toBe(true);
  const after = await load();
  expect(after.edits).toHaveLength(1);
  expect(after.model.openings).toHaveLength(model!.openings.length - 1);
});

test("2-floor project: create, add floors, manifest, each floor GLB sits at its elevation", async () => {
  const { parseManifest, sortFloors } = await import("./project");
  const c = await api.createProject("House");
  if (!c.ok) throw new Error(c.message);
  const h = { wall_height: 3000, ceiling_height: 3000 };
  const add = async (file: string, floor_name: string, elevation: number) => {
    const up = await api.uploadDxf(fixture(file));
    if (!up.ok) throw new Error(up.message);
    return (await import("./jobs")).addFloorJob(c.project_id, { upload_id: up.upload_id, floor_name, elevation, ...h }, undefined, undefined, 20);
  };
  const upper = await add("fixture_openings.dxf", "First", 3200);
  const ground = await add("fixture_a.dxf", "Ground", 0);
  if (!upper.ok || !ground.ok) throw new Error("floor not added");
  expect(await add("fixture_b.dxf", "ground", 6400)).toMatchObject({ ok: false, kind: "error", message: expect.stringMatching(/name|exist|already|duplicate/i) }); // duplicate name: a failed job, not a 422

  const got = await api.getProject(c.project_id);
  if (!got.ok) throw new Error(got.message);
  const m = parseManifest(got.manifest)!;
  expect(sortFloors(m.floors).map((f) => f.name)).toEqual(["Ground", "First"]); // by elevation, not creation
  expect(m.floors).toHaveLength(2); // the failed add left nothing behind
  for (const f of m.floors) {
    expect(f.elevation.source).toBe("user_provided");
    const box = buildingBox((await loadGlb(api.glbUrl(f.generation_id))).scene);
    expect(box.min.y).toBeCloseTo(f.elevation.value / 1000, 3); // the elevation is the base: slab and walls start there
  }
});

test("consolidated DXF: preflight lists floors, generation blocks, confirm creates a 2-floor project", async () => {
  const { parseManifest, sortFloors } = await import("./project");
  const { initialRows, buildSplitRequest } = await import("./split");
  const up = await api.uploadDxf(fixture("fixture_f.dxf"));
  if (!up.ok) throw new Error(up.message);
  const cands = up.floor_candidates ?? [];
  expect(cands).toHaveLength(2);
  expect(up.issues.map((i) => i.code)).toEqual(expect.arrayContaining(["floor_split_unconfirmed", "content_not_reconstructed"]));
  expect(await generateJob({ upload_id: up.upload_id, wall_height: 3000, ceiling_height: 3000 }, undefined, fetch, 50)).toMatchObject({ ok: false, kind: "blocked" });

  const form = { buildingType: "residential" as const, wallHeight: "3000", ceilingHeight: "3000", units: "", doorHeight: "", windowHeight: "", windowSill: "", scaleRatio: "" };
  const rows = initialRows(cands).map((r, i) => ({ ...r, name: ["Ground", "First"][i], elevation: ["0", "3200"][i] }));
  const req = buildSplitRequest(up, form, rows, "Consolidated");
  if (!req.ok) throw new Error(req.errors.join());
  const done = await api.splitUpload(up.upload_id, req.body);
  if (!done.ok) throw new Error(done.message);
  const got = await api.getProject(done.project_id);
  if (!got.ok) throw new Error(got.message);
  const m = parseManifest(got.manifest)!;
  expect(sortFloors(m.floors).map((f) => f.name)).toEqual(["Ground", "First"]);
  for (const f of m.floors) {
    const box = buildingBox((await loadGlb(api.glbUrl(f.generation_id))).scene);
    expect(box.min.y).toBeCloseTo(f.elevation.value / 1000, 3);
  }
});

test("failure paths: non-DXF rejected cleanly; unknown upload and generation are 404", async () => {
  const bad = await api.uploadDxf(new Blob(["not a dxf at all"]));
  expect(bad).toMatchObject({ ok: false, kind: "rejected" });
  expect(!bad.ok && bad.message).not.toMatch(/Traceback|[A-Za-z]:\\|\/tmp\//);

  const unknown = await generateJob({ upload_id: "0".repeat(32), wall_height: 3000, ceiling_height: 3000 }, undefined, fetch, 50);
  expect(unknown).toMatchObject({ ok: false, kind: "not_found" });
  expect((await fetch(api.glbUrl("0".repeat(32)))).status).toBe(404);
});

test("CORS: disallowed origin gets no allow header", async () => {
  const res = await fetch(`${base}/health`, { headers: { Origin: "http://evil.example" } });
  expect(res.headers.get("access-control-allow-origin")).toBeNull();
});

test("changing a parameter regenerates the floor and the served GLB changes (real worker thread)", async () => {
  const jobs = await import("./jobs");
  const projects = await import("./projects");
  const created = await api.createProject("Params");
  if (!created.ok) throw new Error(created.message);
  const pid = (created as unknown as { project_id: string }).project_id;
  const up = await api.uploadDxf(fixture("fixture_a.dxf"));
  if (!up.ok) throw new Error(up.message);
  const add = await jobs.addFloorJob(pid, { upload_id: up.upload_id, floor_name: "Ground", elevation: 0, wall_height: 3000, ceiling_height: 3000 });
  if (!add.ok) throw new Error(add.message);
  const before = await api.getProject(pid);
  if (!before.ok) throw new Error(before.message);
  const gid0 = (before.manifest as { floors: { generation_id: string }[] }).floors[0].generation_id;
  const box0 = buildingBox((await loadGlb(api.glbUrl(gid0))).scene);

  const changed = await jobs.changeParametersJob(pid, { slab_thickness: 400 });
  if (!changed.ok) throw new Error(changed.message);
  const after = await api.getProject(pid);
  if (!after.ok) throw new Error(after.message);
  const gid1 = (after.manifest as { floors: { generation_id: string }[] }).floors[0].generation_id;
  expect(gid1).not.toBe(gid0); // a new generation, so a new GLB url
  const box1 = buildingBox((await loadGlb(api.glbUrl(gid1))).scene);
  expect(box0.min.y).toBeCloseTo(0, 3);
  expect(box1.min.y).toBeCloseTo(0, 3); // the base (grid) does not move...
  const surface = (scene: THREE.Object3D) => {
    let y = NaN;
    scene.traverse((o) => o.userData?.type === "floor_boundary" && (y = new THREE.Box3().setFromObject(o).max.y));
    return y;
  };
  expect(surface((await loadGlb(api.glbUrl(gid0))).scene)).toBeCloseTo(0.2, 3);
  expect(surface((await loadGlb(api.glbUrl(gid1))).scene)).toBeCloseTo(0.4, 3); // ...the finished floor rises with the 400 mm slab
  const p = await projects.getParameters(pid);
  expect(p).toMatchObject({ ok: true, slab_thickness: { value: 400, source: "user_provided" } });
});

// --- the viewer's own logic on real engine output (real server, real GLB) ---
async function generated(name: string, extra: Record<string, unknown> = {}) {
  const up = await api.uploadDxf(fixture(name));
  if (!up.ok) throw new Error(up.message);
  const gen = await generateJob({ upload_id: up.upload_id, ceiling_height: 2700, wall_height: 2700, ...extra } as never, undefined, fetch, 50);
  if (!gen.ok) throw new Error(gen.message);
  const scene = (await loadGlb(api.glbUrl(gen.generation_id))).scene;
  scene.updateMatrixWorld(true);
  return scene;
}

test("slab and walls start together on the ground; the walked floor is the slab top", async () => {
  const { groundLevel } = await import("./ground");
  const scene = await generated("fixture_a.dxf");
  let slabMin = Infinity, slabMax = -Infinity, wallMin = Infinity, boundary = NaN;
  scene.traverse((o) => {
    const b = new THREE.Box3().setFromObject(o);
    if (o.userData?.type === "slab") { slabMin = Math.min(slabMin, b.min.y); slabMax = Math.max(slabMax, b.max.y); }
    if (o.userData?.type === "wall") wallMin = Math.min(wallMin, b.min.y);
    if (o.userData?.type === "floor_boundary") boundary = b.max.y;
  });
  expect(slabMin).toBeCloseTo(0, 6); // the slab starts on the ground...
  expect(wallMin).toBeCloseTo(slabMin, 6); // ...and so do the walls: a closed box, no gap, nothing below the grid
  expect(slabMax).toBeCloseTo(0.2, 6); // the slab fills base .. base + 200 mm
  expect(boundary).toBeCloseTo(slabMax, 6); // the floor you walk on is the slab top
  expect(groundLevel(scene)).toBeCloseTo(slabMin, 6); // the grid sits at that common base
});

test("a wall's aperture box starts at the finished floor, not at the wall's base", async () => {
  const { pickElement } = await import("./pick");
  const scene = await generated("fixture_openings.dxf");
  let wall: THREE.Mesh | undefined;
  scene.traverse((o) => (o.userData?.type === "wall" && o.userData.openings?.length && !wall ? (wall = o as THREE.Mesh) : null));
  const op = wall!.userData.openings[0];
  expect(wall!.userData.floor_offset_mm).toBeCloseTo(200);
  const mid = [(op.span.start[0] + op.span.end[0]) / 2000, -(op.span.start[1] + op.span.end[1]) / 2000];
  const aim = (y: number) => pickElement(scene, new THREE.Ray(new THREE.Vector3(mid[0], y, mid[1] + 3), new THREE.Vector3(0, 0, -1)));
  const lead = op.kind === "door" ? 0.05 : op.sill_height.value / 1000 + 0.05; // just above the opening's floor
  expect(aim(0.2 + lead)?.opening?.id).toBe(op.id); // inside the aperture, counted from the finished floor
  if (op.kind === "door") expect(aim(0.1)?.opening ?? null).toBeNull(); // in the wall's base, under the aperture
});

test("roof and ceiling toggles: with default presets the ceiling is drawn over the roof underside, each switched on its own", async () => {
  const { setCeilingVisible, setRoofVisible } = await import("./roof");
  const scene = await generated("fixture_roofs.dxf", { building_type: "residential" });
  const camera = new THREE.PerspectiveCamera();
  camera.layers.enable(1); // walk mode also draws the ceiling layer
  const drawn = () => {
    const types = new Set<string>();
    scene.traverse((o) => (o as THREE.Mesh).isMesh && o.visible && camera.layers.test(o.layers) && types.add(o.userData.type));
    return types;
  };
  setCeilingVisible(scene, true);
  expect(drawn().has("roof")).toBe(true); // visible to the walking camera
  expect(drawn().has("ceiling")).toBe(true);
  let offset = 0;
  scene.traverse((o) => o.userData?.type === "ceiling" && (o as THREE.Mesh).isMesh && (offset = ((o as THREE.Mesh).material as THREE.Material).polygonOffsetFactor));
  expect(offset).toBeLessThan(0); // wins the shared plane: no z-fight
  setRoofVisible(scene, false);
  expect(drawn().has("roof")).toBe(false);
  expect(drawn().has("ceiling")).toBe(true); // the roof toggle leaves the ceiling alone
  setRoofVisible(scene, true);
  setCeilingVisible(scene, false);
  expect(drawn().has("roof")).toBe(true);
  expect(drawn().has("ceiling")).toBe(false);
});

test("a ceiling lower than the roof is drawn under it", async () => {
  const { setCeilingVisible } = await import("./roof");
  const scene = await generated("fixture_roofs.dxf", { building_type: "residential", ceiling_height: 2400 });
  setCeilingVisible(scene, true);
  let ceiling = false;
  scene.traverse((o) => o.userData?.type === "ceiling" && o.visible && (ceiling = true));
  expect(ceiling).toBe(true);
});

test("real stair and ramp of fixture_stairs: solid from the floor, climbable from their start, walk off and fall", async () => {
  const { collectSupports, fall, stepOnto, stepUpLimit } = await import("./ground");
  const scene = await generated("fixture_stairs.dxf", { ceiling_height: 3000, wall_height: 3000, building_type: "residential", stair_rise: 160, stair_run: 250 });
  const supports = collectSupports(scene);
  const limit = stepUpLimit(scene);
  expect(limit).toBeCloseTo(0.16 + 0.02); // from the stair's own riser
  const floor = 0.2; // finished floor: base 0 + the 200 mm slab
  const into = (x: number, z: number, feet: number, from: [number, number]) => stepOnto(x, z, feet, Math.hypot(x - from[0], z - from[1]), supports, floor, limit);
  // the stair occupies x 0.45..5.2, z -1.5..-0.5 (plan y 500..1500); the ramp z -3.5..-2.5; the lane between is free floor
  expect(into(2.5, -0.55, floor, [2.5, -0.4]).ok).toBe(false); // the side of tread 9, from the floor
  expect(into(2.5, -1.45, floor, [2.5, -1.6]).ok).toBe(false); // the other side
  expect(into(0.75, -1.0, floor, [0.6, -1.0]).ok).toBe(false); // the second riser from the floor: too high a step
  expect(into(0.5, -1.0, floor, [0.35, -1.0])).toMatchObject({ ok: true }); // the first tread: allowed (a step)
  expect(into(3.0, -2.55, floor, [3.0, -2.4]).ok).toBe(false); // the side of the ramp (2 m up there)
  expect(into(3.0, -3.0, floor, [3.0, -3.6]).ok).toBe(false); // under the ramp: not passable from below
  // climbing the flight works: tread by tread to the top tread
  let x = 0.3, feet = floor;
  while (x < 5.1) {
    const nx = x + 0.05;
    const st = stepOnto(nx, -1.0, feet, 0.05, supports, floor, limit);
    expect(st.ok).toBe(true);
    x = nx;
    if (st.ok && st.ground > feet) feet = st.ground;
  }
  expect(feet).toBeCloseTo(floor + 19 * 0.16, 3);
  // ...and so does the ramp from its start
  let rx = 0.35, rf = floor;
  while (rx < 5.1) {
    const nx = rx + 0.05;
    const st = stepOnto(nx, -3.0, rf, 0.05, supports, floor, limit);
    expect(st.ok).toBe(true);
    rx = nx;
    if (st.ok && st.ground > rf) rf = st.ground;
  }
  expect(rf).toBeGreaterThan(2.5);
  // from the high end of the stair, stepping off its side: allowed, the ground is the floor, and gravity
  // brings the feet down smoothly
  const off = stepOnto(2.5, -0.45, floor + 1.0, 0.05, supports, floor, limit);
  expect(off.ok).toBe(true);
  expect(off.ok && off.ground).toBeCloseTo(floor, 3);
  let y = floor + 1.0, vy = 0, frames = 0;
  while (y > floor && frames < 600) {
    ({ feet: y, vy } = fall(y, floor, vy, 1 / 60));
    frames++;
  }
  expect(y).toBeCloseTo(floor, 6);
  expect(frames).toBeGreaterThan(15); // eased fall, not a jump
}, 120_000);

test("a door of fixture_openings opens about its hinge and becomes passable", async () => {
  const { blocking, animate, buildDoors, toggle } = await import("./doors");
  const scene = await generated("fixture_openings.dxf");
  const doors = buildDoors(scene);
  expect(doors.map((d) => d.opening.id).sort()).toEqual(["opening-003", "opening-004", "opening-007"]); // doors with swing arcs
  const d = doors.find((x) => x.opening.id === "opening-003")!;
  const closed = new THREE.Box3().setFromObject(d.leaf);
  expect(blocking(doors)).toContain(d.leaf);
  toggle(d);
  for (let i = 0; i < 80; i++) animate(doors, 0.02);
  const open = new THREE.Box3().setFromObject(d.leaf);
  expect(blocking(doors)).not.toContain(d.leaf);
  // hinged at the start (x = 7.55), opening toward +y (three -z): the leaf now runs along z, hung at x = 7.55
  expect(open.max.x - open.min.x).toBeLessThan(0.1);
  expect(closed.max.x - closed.min.x).toBeGreaterThan(0.7);
  expect(open.min.z).toBeLessThan(-0.7);
});


test("raising the ceiling regenerates the stair at the new height in the served GLB; the walls alone do not move it", async () => {
  const jobs = await import("./jobs");
  const created = await api.createProject("Stairs params");
  if (!created.ok) throw new Error(created.message);
  const pid = (created as unknown as { project_id: string }).project_id;
  const up = await api.uploadDxf(fixture("fixture_stairs.dxf"));
  if (!up.ok) throw new Error(up.message);
  const add = await jobs.addFloorJob(pid, { upload_id: up.upload_id, floor_name: "G", elevation: 0, ceiling_height: 3000, wall_height: 3000, stair_rise: 160, stair_run: 250 } as never);
  if (!add.ok) throw new Error(add.message);
  const top = async () => {
    const m = await api.getProject(pid);
    if (!m.ok) throw new Error(m.message);
    const gid = (m.manifest as { floors: { generation_id: string }[] }).floors[0].generation_id;
    const scene = (await loadGlb(api.glbUrl(gid))).scene;
    let y = NaN;
    scene.traverse((o) => o.userData?.type === "stair" && (y = new THREE.Box3().setFromObject(o).max.y));
    return y;
  };
  // finished floor 0.2 m; total rise = ceiling + 200 mm slab = the distance to the next finished floor;
  // risers = round(total / 160); the top tread is one riser below that floor (0.2 + (risers - 1) * total / risers)
  const tread = (total: number, risers: number) => 0.2 + ((risers - 1) * total) / risers / 1000;
  expect(await top()).toBeCloseTo(tread(3200, 20), 3); // 3.24
  for (const [body, total, risers] of [
    [{ ceiling_height: 4000 }, 4200, 26], // the ceiling rises: the stair follows at once, no walking needed
    [{ wall_height: 5000 }, 4200, 26], // walls above the ceiling: the next floor does not move, nor does the stair
    [{ ceiling_height: 3000, wall_height: 3000 }, 3200, 20],
  ] as const) {
    const r = await jobs.changeParametersJob(pid, body);
    if (!r.ok) throw new Error(r.message);
    expect(await top()).toBeCloseTo(tread(total, risers), 3);
  }
}, 120_000);


test("a tall ceiling alone no longer leaves the walls and roof short: everything is there from the first frame", async () => {
  // ceiling 9000 with the default wall height used to give walls and a roof at 2.9 m with the ceiling and the
  // stair continuing above (hidden under the roof until the walker climbed up through it)
  const scene = await generated("fixture_stairs.dxf", { building_type: "residential", ceiling_height: 9000, wall_height: undefined, stair_rise: 160, stair_run: 250 });
  const top = (type: string) => {
    let y = -Infinity, low = Infinity;
    scene.traverse((o) => {
      if (o.userData?.type !== type) return;
      const b = new THREE.Box3().setFromObject(o);
      y = Math.max(y, b.max.y);
      low = Math.min(low, b.min.y);
    });
    return { top: y, bottom: low };
  };
  const ceilingPlane = top("ceiling").top; // finished floor 0.2 + 9.0
  expect(ceilingPlane).toBeCloseTo(9.2, 3);
  expect(top("wall").top).toBeGreaterThanOrEqual(ceilingPlane - 1e-6); // walls reach the ceiling
  // the roof sits on top of them; only its eave edge, 500 mm out along a 30 deg slope, hangs below the wall tops
  expect(top("roof").bottom).toBeGreaterThanOrEqual(ceilingPlane - 0.5 * Math.tan(Math.PI / 6) - 1e-6);
  // and every mesh the walking camera should draw is visible on its layers (nothing is hidden by a rule)
  const camera = new THREE.PerspectiveCamera();
  camera.layers.enable(1);
  const { setCeilingVisible } = await import("./roof");
  setCeilingVisible(scene, true);
  const hidden: string[] = [];
  scene.traverse((o) => (o as THREE.Mesh).isMesh && !(o.visible && camera.layers.test(o.layers)) && hidden.push(o.userData.type));
  expect(hidden).toEqual([]);
}, 120_000);
