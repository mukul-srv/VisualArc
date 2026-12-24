// Server-baked light (R2 S4). The furnished scene as the viewer shows it (doors closed, open top, glass left
// out) is hashed; that key names the bake. Baking uploads the same scene; loading swaps each mesh's geometry
// and material for a copy with a second UV set and a light map, and puts the originals back on request.
// The engine GLB and the exact geometry used for measuring are never changed.
import * as THREE from "three";
import { DRACOLoader } from "three/examples/jsm/loaders/DRACOLoader.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { GLTFExporter } from "three/examples/jsm/exporters/GLTFExporter.js";
import { API_BASE, send } from "./api";
import { bakeJob, STAGE_LABEL } from "./jobs";

/** Part of the scene key: bump when the bake script or the export below changes what a bake looks like. */
export const BAKE_VERSION = 3; // 3: room lamps hang under the floor's own ceiling height
// Facade parts (`facade_part`: skin, plinth, sills ...) are closed solids and are baked like walls (not open-top). They add
// meshes to the signature of every model with walls, so a bake made before them has another key and is never reused:
// no version bump was needed.
const OPEN_TOP = new Set(["roof", "roof_part", "roof_decor", "ceiling"]);

export type Light = "day" | "eve" | "live";
export type BakeState = { enabled: boolean; canBake: boolean; available: boolean; light: Light; busy: string | null; note: string | null };
export const NO_BAKE: BakeState = { enabled: false, canBake: false, available: false, light: "day", busy: null, note: null };

type Mat = THREE.MeshStandardMaterial;
/** `matrix`: the mesh in its floor root's frame, with doors closed. */
export type BakeItem = { mesh: THREE.Mesh; matrix: THREE.Matrix4; sig: string };

const opacityOf = (m: THREE.Material) => (m.userData.orig?.opacity as number | undefined) ?? m.opacity; // not the ghost's

function signature(mesh: THREE.Mesh, matrix: THREE.Matrix4): string {
  const m = mesh.material as Mat;
  const pos = mesh.geometry.getAttribute("position");
  const v = new THREE.Vector3();
  let h = 2166136261;
  for (let i = 0; i < pos.count; i++) {
    v.fromBufferAttribute(pos, i).applyMatrix4(matrix);
    for (const c of [v.x, v.y, v.z]) h = Math.imul(h ^ Math.round(c * 1000), 16777619); // millimetres
  }
  // the side as first seen (or before the cut): the cutaway and walking flip it for a while
  const side = (m.userData.bakeSide ??= m.userData.cutSide?.side ?? m.side) as number;
  const look = [m.color.r, m.color.g, m.color.b, m.roughness, m.metalness, m.alphaTest, side].map((n) => n.toFixed(3));
  return [mesh.userData.type ?? "", pos.count, mesh.geometry.index?.count ?? 0, h >>> 0, ...look, m.map?.name ?? ""].join(",");
}

/** The meshes of one floor that are baked, in a stable order (the index is the mesh's id in the bake). */
export function bakeItems(root: THREE.Object3D, doorPivots: Set<THREE.Object3D>): BakeItem[] {
  const out: BakeItem[] = [];
  const walk = (o: THREE.Object3D, parent: THREE.Matrix4) => {
    const ud = o.userData;
    if (!o.visible || ud.relief || ud.cap === true || ud.gizmo || ud.overhead) return;
    o.updateMatrix();
    const local = doorPivots.has(o) ? new THREE.Matrix4().makeTranslation(o.position) : o.matrix;
    const matrix = parent.clone().multiply(local);
    const mesh = o as THREE.Mesh;
    const m = mesh.material as Mat | undefined;
    if (mesh.isMesh && !OPEN_TOP.has(ud.type) && m && !Array.isArray(m) && m.isMeshStandardMaterial && opacityOf(m) >= 1)
      out.push({ mesh, matrix, sig: signature(mesh, matrix) });
    o.children.forEach((c) => walk(c, matrix));
  };
  root.children.forEach((c) => walk(c, new THREE.Matrix4())); // the root's own placement and visibility do not count
  return out.sort((a, b) => (a.sig < b.sig ? -1 : a.sig > b.sig ? 1 : 0));
}

export async function sceneKey(items: BakeItem[]): Promise<string> {
  const data = new TextEncoder().encode(`${BAKE_VERSION}\n${items.map((i) => i.sig).join("\n")}`);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** The upload: one node per item, world coordinates, only what Cycles needs (nothing from userData). */
export function exportGroup(items: BakeItem[]): THREE.Group {
  const group = new THREE.Group();
  items.forEach(({ mesh, matrix }, i) => {
    const geo = new THREE.BufferGeometry();
    for (const name of ["position", "normal", "uv"]) {
      const a = mesh.geometry.getAttribute(name);
      if (!a) continue;
      const size = a.itemSize;
      const data = new Float32Array(a.count * size);
      for (let v = 0; v < a.count; v++) for (let c = 0; c < size; c++) data[v * size + c] = a.getComponent(v, c);
      geo.setAttribute(name, new THREE.BufferAttribute(data, size));
    }
    if (mesh.geometry.index) geo.setIndex(Array.from(mesh.geometry.index.array));
    geo.applyMatrix4(matrix);
    const m = mesh.material as Mat;
    // metalness 0: three's default material is fully metallic, which bakes black
    const copy = new THREE.MeshStandardMaterial({ color: m.color, map: m.map, roughness: m.roughness, metalness: 0, alphaTest: m.alphaTest, side: m.side });
    const node = new THREE.Mesh(geo, copy);
    node.userData = { bake: i };
    group.add(node);
  });
  return group;
}

export async function exportGlb(group: THREE.Group): Promise<ArrayBuffer> {
  const materials = group.children.map((c) => (c as THREE.Mesh).material as Mat);
  const deadline = Date.now() + 30_000;
  while (materials.some((m) => m.map && !m.map.image)) {
    if (Date.now() > deadline) throw new Error("Some textures did not load; reload the page and bake again.");
    await new Promise((r) => setTimeout(r, 200));
  }
  // textures only tint the bounced light: small JPEGs keep the upload to a few MB (PNG only where alpha matters)
  // the textures are the live scene's own: the hint is taken back after the export
  const hinted = new Map<THREE.Texture, unknown>();
  for (const m of materials)
    if (m.map && !m.alphaTest && !hinted.has(m.map)) {
      hinted.set(m.map, m.map.userData.mimeType);
      m.map.userData.mimeType = "image/jpeg";
    }
  try {
    return (await new GLTFExporter().parseAsync(group, { binary: true, maxTextureSize: 256 })) as ArrayBuffer;
  } finally {
    hinted.forEach((was, texture) => {
      if (was === undefined) delete texture.userData.mimeType;
      else texture.userData.mimeType = was;
    });
    group.children.forEach((c) => (c as THREE.Mesh).geometry.dispose());
    materials.forEach((m) => m.dispose());
  }
}

const AMBIENT_FLOOR = 0.06;
type Atlas = { texture: THREE.Texture; scale: number };
export type Loaded = { geometries: THREE.BufferGeometry[]; day: Atlas; eve: Atlas };

/** Swap the items to their baked geometry and light map; the returned function puts the originals back. */
export function swapBake(items: BakeItem[], bake: Loaded, light: "day" | "eve"): () => void {
  const { texture, scale } = bake[light];
  const undo = items.map(({ mesh }, i) => {
    const { geometry, material } = mesh;
    const m = (material as Mat).clone();
    m.lightMap = texture;
    m.lightMapIntensity = Math.PI * scale; // Cycles' diffuse pass is irradiance / pi
    m.metalness = 0; // shortcut: no reflections under baked light, so metals read as paint; add a probe if it shows
    m.metalnessMap = null;
    // a faint floor: faces that touched a wall bake black, and the cutaway lays some of them open
    m.emissive.copy(m.color).multiplyScalar(AMBIENT_FLOOR);
    m.emissiveMap = m.map;
    m.clippingPlanes = null; // the viewer's cut pass sets them again
    mesh.geometry = bake.geometries[i];
    mesh.material = m;
    return () => {
      mesh.geometry = geometry;
      mesh.material = material;
      m.dispose();
    };
  });
  return () => undo.forEach((f) => f());
}

// ceilings are not in the bake (it is open-top): a flat glow that follows the walls' colour of light
const CEILING_GLOW = { day: new THREE.Color(0.62, 0.57, 0.5), eve: new THREE.Color(0.5, 0.3, 0.17) };

/** With the live lights off, what is not in the bake (glass, the cutaway's lids, ceilings) lights itself. */
export function selfLight(root: THREE.Object3D, on: boolean, light: "day" | "eve" = "day"): void {
  root.traverse((o) => {
    const m = (o as THREE.Mesh).material as Mat | undefined;
    if (!m || Array.isArray(m) || !m.isMeshStandardMaterial || m.lightMap || !(o.userData.cap === true || o.userData.type === "ceiling" || opacityOf(m) < 1)) return;
    m.emissive.copy(m.color).multiplyScalar(on ? 0.5 : 0);
    if (on && o.userData.type === "ceiling") m.emissive.copy(m.color).multiply(CEILING_GLOW[light]);
  });
}

function disposeBake(b: Loaded): void {
  b.geometries.forEach((g) => g.dispose());
  b.day.texture.dispose();
  b.eve.texture.dispose();
}

async function loadBake(url: (name: string) => string, scales: { day_scale: number; eve_scale: number }, items: BakeItem[]): Promise<Loaded> {
  const draco = new DRACOLoader().setDecoderPath("/landing/draco/");
  const made: { dispose: () => void }[] = [];
  const atlas = async (name: "day" | "eve") => {
    const texture = await new THREE.TextureLoader().loadAsync(url(name));
    made.push(texture);
    Object.assign(texture, { colorSpace: THREE.SRGBColorSpace, flipY: false, channel: 1 });
    return { texture, scale: scales[`${name}_scale`] };
  };
  const model = async () => {
    const { scene } = await new GLTFLoader().setDRACOLoader(draco).loadAsync(url("glb"));
    scene.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      made.push(mesh.geometry);
      [mesh.material].flat().forEach((m) => m.dispose()); // the viewer's own materials are used, never these
    });
    return scene;
  };
  const parts = [model(), atlas("day"), atlas("eve")] as const;
  try {
    const [scene, day, eve] = await Promise.all(parts);
    const geometries: THREE.BufferGeometry[] = [];
    scene.updateMatrixWorld(true);
    scene.traverse((o) => {
      const mesh = o as THREE.Mesh;
      const id = mesh.userData.bake as number | undefined;
      if (!mesh.isMesh || id === undefined || !items[id] || !mesh.geometry.getAttribute("uv1")) return;
      geometries[id] = mesh.geometry.applyMatrix4(items[id].matrix.clone().invert().multiply(mesh.matrixWorld));
    });
    // a mesh without its bake would render black: all or nothing
    if (items.some((_, i) => !geometries[i])) throw new Error("the bake does not cover the whole scene");
    return { geometries, day, eve };
  } catch (e) {
    await Promise.allSettled(parts); // what is still loading must land before it can be freed
    made.forEach((x) => x.dispose());
    throw e;
  } finally {
    draco.dispose();
  }
}

type Floor = { root: THREE.Object3D; generation: string };
export type BakeHost = {
  floors: () => Floor[] | null; // null: still loading or staging, or not an API model
  doorPivots: () => Set<THREE.Object3D>;
  allowed: () => boolean; // the current view can show baked light
  around: (swap: () => void) => void; // run a material swap, keeping selection, lights, ghosting and cut right
  found: () => void; // a bake for the scene as it is now was loaded for the first time
  state: (s: BakeState) => void;
  share: string | null;
  load?: typeof loadBake; // injectable for tests (the real one needs a browser)
};
type Meta = { enabled: boolean; can_bake: boolean; bake: { day_scale: number; eve_scale: number } | null };

/** Keeps the scene on the right light: re-hash after a scene change, swap when the view allows it. */
export function createBaker(host: BakeHost) {
  let s: BakeState = { ...NO_BAKE };
  let dead = false;
  let token = 0; // a newer scene makes older responses worthless
  let timer: ReturnType<typeof setTimeout> | undefined;
  let current: { root: THREE.Object3D; items: BakeItem[]; bake: Loaded }[] | null = null;
  let shown: { light: Light; undo: (() => void)[] } | null = null;
  let found = false;
  const settled = new Set<string>(); // cache keys whose load has finished: only those can be evicted
  const cache = new Map<string, Promise<Loaded>>(); // the promise, so a second check joins a load in flight
  const set = (change: Partial<BakeState>) => {
    s = { ...s, ...change };
    if (!dead) host.state(s);
  };
  const scan = async (f: Floor) => {
    const items = bakeItems(f.root, host.doorPivots());
    return { ...f, items, key: await sceneKey(items) };
  };
  const base = (generation: string, key: string) => `${API_BASE}/api/v1/generations/${generation}/bakes/${key}`;
  const query = host.share ? `?share=${encodeURIComponent(host.share)}` : "";

  const restore = () => {
    if (!shown) return;
    shown.undo.forEach((f) => f());
    shown = null;
    current?.forEach((c) => selfLight(c.root, false));
  };
  /** Show the live materials until the next sync. */
  const off = () => {
    if (shown) host.around(restore);
  };
  const sync = () => {
    if (dead) return;
    const want = current && s.light !== "live" && host.allowed() ? s.light : null;
    if ((shown?.light ?? null) === want) return;
    host.around(() => {
      restore();
      if (!want || !current) return;
      shown = { light: want, undo: current.map((c) => swapBake(c.items, c.bake, want)) };
    });
  };

  /** Back to live materials now (they are about to change). */
  const stale = () => {
    token++;
    clearTimeout(timer);
    off();
    current = null;
    if (s.available) set({ available: false });
  };

  const check = async () => {
    const mine = ++token;
    const floors = host.floors();
    if (!floors?.length || !globalThis.crypto?.subtle) return; // plain http off localhost: no hashing, live light
    try {
      const scanned = await Promise.all(floors.map(scan));
      const metas = await Promise.all(scanned.map((f) => send<Meta>(() => fetch(base(f.generation, f.key) + query, { credentials: "include" }))));
      if (mine !== token || dead) return;
      const ready = metas.flatMap((m) => (m.ok && m.bake ? [m.bake] : []));
      set({ enabled: metas.every((m) => m.ok && m.enabled), canBake: metas.every((m) => m.ok && m.can_bake) });
      if (ready.length !== scanned.length) return;
      const loaded = await Promise.all(scanned.map(async (f, i) => {
        const at = `${f.generation}/${f.key}`;
        let load = cache.get(at);
        if (!load) {
          load = (host.load ?? loadBake)((name) => `${base(f.generation, f.key)}/${name}${query}`, ready[i], f.items);
          cache.set(at, load);
          load.then(() => settled.add(at), () => cache.delete(at)); // a failed load is tried again next time
        }
        return { root: f.root, items: f.items, bake: await load };
      }));
      if (mine !== token || dead) return;
      off(); // live materials while stale bakes are freed; sync below shows the new one
      current = loaded;
      const keep = new Set(scanned.map((f) => `${f.generation}/${f.key}`));
      for (const [k, load] of cache) {
        if (keep.has(k) || !settled.has(k)) continue; // shown now, or still loading (a later check may join it)
        cache.delete(k);
        settled.delete(k);
        void load.then(disposeBake, () => {});
      }
      set({ available: true, note: null });
      if (!found) {
        found = true;
        host.found();
      }
      sync();
    } catch {
      if (mine === token) set({ note: "The saved bake could not be loaded: showing live light." });
    }
  };

  return {
    sync,
    off,
    stale,
    /** The scene changed (or finished loading): live light until a bake for it is found. */
    changed() {
      if (dead) return;
      stale();
      timer = setTimeout(check, 150); // the viewer changes materials and lights in several steps
    },
    on: () => shown !== null,
    shownLight: () => (shown?.light === "eve" ? "eve" : "day") as "day" | "eve",
    setLight(light: Light) {
      set({ light });
      sync();
    },
    /** Upload every floor that has no bake and wait for the server to bake it. */
    async bake() {
      const floors = host.floors();
      if (s.busy || !floors?.length) return;
      set({ busy: "Preparing the scene", note: null });
      try {
        if (!globalThis.crypto?.subtle) throw new Error("This browser cannot bake over an insecure connection.");
        // copied now, so a change made while uploading cannot mix two looks under one key
        const todo = await Promise.all(floors.map(async (f) => {
          const items = bakeItems(f.root, host.doorPivots());
          const group = exportGroup(items);
          return { generation: f.generation, key: await sceneKey(items), group };
        }));
        for (const [i, f] of todo.entries()) {
          const which = todo.length > 1 ? `Floor ${i + 1} of ${todo.length}: ` : "";
          const have = await send<Meta>(() => fetch(base(f.generation, f.key), { credentials: "include" }));
          if (have.ok && have.bake) continue;
          const glb = await exportGlb(f.group);
          if (dead) return;
          const r = await bakeJob(f.generation, f.key, glb, (p) => set({ busy: `${which}${STAGE_LABEL[p.stage] ?? p.stage}, ${p.progress}%` }));
          if (dead) return;
          if (!r.ok) return set({ busy: null, note: r.message });
        }
        set({ busy: null, light: s.light === "live" ? "day" : s.light });
        await check();
        if (!current) set({ note: s.note ?? "The scene changed while baking: showing live light. Bake again for this look." });
      } catch (e) {
        set({ busy: null, note: e instanceof Error ? e.message : "Baking failed." });
      }
    },
    dispose() {
      stale();
      dead = true;
      cache.forEach((load) => void load.then(disposeBake, () => {})); // one still loading is freed when it lands
      cache.clear();
    },
  };
}
export type Baker = ReturnType<typeof createBaker>;
