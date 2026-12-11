import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { DRACOLoader } from "three/examples/jsm/loaders/DRACOLoader.js";
import { clamp } from "./site";

// CC0 scans (public/furniture, built by scripts/build-furniture.py) that replace the parametric pieces when one fits.
// Models are normalised: origin at floor centre-bottom, front toward +z, y up, metres. Everything here is staging.
export type Entry = { kind: string; file: string; w: number; d: number; h: number; tris: number; source: string };
export type Fit = { sx: number; sy: number; sz: number };
export type Size = { w: number; d: number; h: number };

const FREE = new Set(["plant"]); // free-standing: sized by height, the footprint may overrun its slot a little

/** FNV-1a: the same id always gives the same number, so a room looks the same on every load. */
export function hashId(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

/** Scale to make model `e` fill a piece `p` (metres), or null when its proportions are too far from the slot. */
export function fitModel(kind: string, e: Size, p: Size): Fit | null {
  const sx = p.w / e.w, sz = p.d / e.d, sh = p.h / e.h;
  if (![sx, sz, sh].every((n) => Number.isFinite(n) && n > 0)) return null;
  if (FREE.has(kind)) {
    const s = Math.min(sh, 1.4 * sx, 1.4 * sz);
    return s < 0.5 || s > 2 ? null : { sx: s, sy: s, sz: s };
  }
  const ratio = sx / sz;
  if (ratio > 1.6 || ratio < 1 / 1.6) return null; // a round table does not stretch into a long one
  const [fx, fz] = ratio > 0.85 && ratio < 1.18 ? [Math.min(sx, sz), Math.min(sx, sz)] : [sx, sz];
  const mid = Math.sqrt(fx * fz);
  if (sh / mid < 0.5 || sh / mid > 2) return null;
  return { sx: fx, sy: Math.min(sh, clamp(sh, 0.8 * mid, 1.25 * mid)), sz: fz }; // never taller than the slot: the slot is already cut to the walls
}

/** The variant for a piece: deterministic from its id, among the models of its kind that fit its slot. */
export function chooseModel(index: readonly Entry[] | null, kind: string, id: string, p: Size, salt = ""): { entry: Entry; fit: Fit } | null {
  const ok = (index ?? []).flatMap((entry) => {
    const fit = entry.kind === kind ? fitModel(kind, entry, p) : null;
    return fit ? [{ entry, fit }] : [];
  });
  return ok.length ? ok[hashId(id + salt) % ok.length] : null;
}

let indexP: Promise<Entry[] | null> | null = null;
let indexNow: Entry[] | null | undefined;
/** A synchronous look at the model list: undefined while it loads, null when it could not be loaded. */
export const loadedIndex = () => indexNow;
/** The model list, fetched once; null when it is missing or broken (the parametric pieces stay). */
export function loadIndex(): Promise<Entry[] | null> {
  indexP ??= fetch("/furniture/index.json")
    .then((r) => (r.ok ? r.json() : null))
    .then((j) => (indexNow = Array.isArray(j) ? (j as Entry[]) : null))
    .catch(() => (indexNow = null));
  return indexP;
}

let loader: GLTFLoader | null = null;
function loadGlb(file: string): Promise<THREE.Group | null> {
  loader ??= new GLTFLoader().setDRACOLoader(new DRACOLoader().setDecoderPath("/landing/draco/"));
  return loader.loadAsync(`/furniture/${file}`).then((g) => g.scene);
}

function disposeTemplate(g: THREE.Object3D): void {
  g.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    m.geometry.dispose();
    for (const mat of [m.material].flat() as THREE.MeshStandardMaterial[]) {
      for (const v of Object.values(mat)) if ((v as THREE.Texture)?.isTexture) (v as THREE.Texture).dispose();
      mat.dispose();
    }
  });
}

const warned = new Set<string>();

/** The loaded models of one staged group: each file is fetched once, everything is freed with the group. */
export class Models {
  dead = false;
  private files = new Map<string, Promise<THREE.Group | null>>();
  private owned: THREE.Group[] = [];
  constructor(private load: (file: string) => Promise<THREE.Group | null> = loadGlb) {}
  get(file: string): Promise<THREE.Group | null> {
    let p = this.files.get(file);
    if (!p) {
      p = this.load(file)
        .then((g) => {
          if (!g) return null;
          if (this.dead) {
            disposeTemplate(g); // the model went away while this was loading
            return null;
          }
          this.owned.push(g);
          return g;
        })
        .catch((e) => {
          this.files.delete(file); // a network error may pass: ask again next time, say so once
          if (!warned.has(file)) {
            warned.add(file);
            console.warn("furniture model %s could not be loaded; the plain piece is shown", file, e);
          }
          return null;
        });
      this.files.set(file, p);
    }
    return p;
  }
  dispose(): void {
    this.dead = true;
    this.owned.forEach(disposeTemplate);
    this.owned = [];
  }
}

/** A placeable copy of a template: shared geometry (owned by `Models`), its own materials (ghosting changes them per floor). */
export function cloneModel(tpl: THREE.Group, fit: Fit): THREE.Group {
  const g = new THREE.Group();
  const c = tpl.clone(true);
  c.traverse((o) => {
    const m = o as THREE.Mesh;
    o.userData = { ...o.userData, decor: true };
    if (!m.isMesh) return;
    m.userData.sharedGeometry = true;
    m.material = Array.isArray(m.material) ? m.material.map((x) => x.clone()) : m.material.clone();
    m.castShadow = m.receiveShadow = true;
  });
  g.add(c);
  g.scale.set(fit.sx, fit.sy, fit.sz);
  g.userData.decor = true;
  g.userData.model = true;
  return g;
}

export type Prop = { kind: "prop-vase" | "prop-books"; x: number; scale: number };
const TOPS = new Set(["coffee-table", "sideboard", "console"]);
/** Small things on a surface, seeded by the piece id. Each sits wholly inside the top: x is the offset from its centre (metres). */
export function propsFor(kind: string, id: string, w: number, d: number, index: readonly Entry[] | null): { entry: Entry; x: number; scale: number }[] {
  if (!TOPS.has(kind) || !index) return [];
  const h = hashId(id + "props");
  const want: Prop["kind"][] = kind === "coffee-table" ? [h % 2 ? "prop-books" : "prop-vase"] : w > 1.1 ? ["prop-vase", h % 2 ? "prop-books" : "prop-vase"] : ["prop-vase"];
  const out: { entry: Entry; x: number; scale: number }[] = [];
  want.forEach((k, i) => {
    const list = index.filter((e) => e.kind === k);
    const entry = list.length ? list[hashId(id + k + i) % list.length] : null;
    if (!entry) return;
    const target = k === "prop-books" ? 0.28 : 0.22 + (hashId(id + "t" + i) % 12) / 100; // metres: books wide, vases tall
    let scale = k === "prop-books" ? target / entry.w : target / entry.h;
    const slotX = want.length === 1 ? ((h >> 3) % 3 - 1) * w * 0.2 : (i ? 1 : -1) * w * 0.3;
    const room = Math.min(w / 2 - Math.abs(slotX) - 0.04, d / 2 - 0.03);
    scale = Math.min(scale, (2 * room) / Math.max(entry.w, entry.d)); // stay inside the top
    if (entry.w * scale < 0.04) return;
    out.push({ entry, x: slotX, scale });
  });
  return out;
}
