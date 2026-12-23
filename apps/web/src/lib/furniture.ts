import * as THREE from "three";
import { furnish, type FloorIn, type Piece } from "./furnish";
import { applyFurnitureOps, type Dropped, type FurnitureOp } from "./furniture-edits";
import { chooseModel, cloneModel, fitModel, loadedIndex, loadIndex, Models, propsFor, type Entry } from "./furniture-models";
import { CEILING_LAYER } from "./walk";

// Parametric furniture from simple solids: each piece is built to its own width, so it fits the wall exactly.
// Local frame: x = width, z = front (the side a person faces), y = up. Metres.
const PAL = {
  oak: "#b9895c", walnut: "#6e4c36", oat: "#cdbfa6", clay: "#a65c42", graphite: "#383b40", white: "#f0eee8",
  shadow: "#8b8378", steel: "#b8bbc0", wine: "#9c4a43", navy: "#46566e", stone: "#d9d3c7", leaf: "#5f7d54", black: "#1d1f22", glass: "#aac4cc", rug: "#d9cfbf", lamp: "#f3e3c3",
};
// caches live for one buildFurniture call: the group owns its geometries and materials (see disposeFurniture)
let mats = new Map<string, THREE.MeshStandardMaterial>();
let geos = new Map<string, THREE.BufferGeometry>();
// the cutaway clips a material, not a mesh: what it cuts must not share materials with what it leaves whole
let cutOwn = false;
function mat(color: string, rough = 0.85, metal = 0, opacity = 1): THREE.MeshStandardMaterial {
  const k = `${color}/${rough}/${metal}/${opacity}${cutOwn ? "/cut" : ""}`;
  let m = mats.get(k);
  if (!m) mats.set(k, (m = new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal, transparent: opacity < 1, opacity })));
  return m;
}
function bulb(): THREE.MeshStandardMaterial {
  const m = mat("#fff4dc", 0.6);
  m.emissive.set("#ffdf9e"); // the only use of this colour: the key is its own
  return m;
}
function cached(key: string, make: () => THREE.BufferGeometry): THREE.BufferGeometry {
  let geo = geos.get(key);
  if (!geo) geos.set(key, (geo = make()));
  return geo;
}
const key = (...n: number[]) => n.map((v) => v.toFixed(3)).join("/");
type G = THREE.Group;
function add(g: G, geo: THREE.BufferGeometry, m: THREE.Material, x: number, y: number, z: number): THREE.Mesh {
  const o = new THREE.Mesh(geo, m);
  o.position.set(x, y, z);
  o.castShadow = o.receiveShadow = !m.transparent;
  g.add(o);
  return o;
}
/** `y` is the underside. */
function box(g: G, w: number, h: number, d: number, x: number, y: number, z: number, color: string, rough = 0.85, bevel = true): void {
  const r = bevel && Math.min(w, h, d) > 0.03 ? Math.min(0.025, Math.min(w, h, d) / 4) : 0;
  add(g, r ? roundBox(w, h, d, r) : cached(`box/${key(w, h, d)}`, () => new THREE.BoxGeometry(w, h, d)), mat(color, rough), x, y + h / 2, z);
}
function roundBox(w: number, h: number, d: number, r: number): THREE.BufferGeometry {
  return cached(`round/${key(w, h, d, r)}`, () => {
    // a box with its edges pulled in: cheap soft edge without an extra dependency
    const geo = new THREE.BoxGeometry(w, h, d, 3, 3, 3);
    const p = geo.attributes.position;
    const v = new THREE.Vector3();
    for (let i = 0; i < p.count; i++) {
      v.fromBufferAttribute(p, i);
      const q = new THREE.Vector3(Math.max(-w / 2 + r, Math.min(w / 2 - r, v.x)), Math.max(-h / 2 + r, Math.min(h / 2 - r, v.y)), Math.max(-d / 2 + r, Math.min(d / 2 - r, v.z)));
      const dir = v.clone().sub(q);
      if (dir.lengthSq() > 1e-12) v.copy(q).add(dir.setLength(r));
      p.setXYZ(i, v.x, v.y, v.z);
    }
    geo.computeVertexNormals();
    return geo;
  });
}
/** A cushion shape: a sphere pushed toward its bounding box. Smaller `flat` = squarer plan, `puff` = rounder top. */
function soft(g: G, w: number, h: number, d: number, x: number, y: number, z: number, color: string, flat = 0.4, puff = 0.9): void {
  const geo = cached(`soft/${key(flat, puff)}`, () => {
    const s = new THREE.SphereGeometry(1, 24, 12);
    const p = s.attributes.position;
    const pow = (v: number, e: number) => Math.sign(v) * Math.abs(v) ** e;
    for (let i = 0; i < p.count; i++) p.setXYZ(i, pow(p.getX(i), flat), pow(p.getY(i), puff), pow(p.getZ(i), flat));
    s.computeVertexNormals();
    return s;
  });
  add(g, geo, mat(color, 0.95), x, y + h / 2, z).scale.set(w / 2, h / 2, d / 2);
}
function cyl(g: G, r1: number, r2: number, h: number, x: number, y: number, z: number, color: string, rough = 0.8, metal = 0): THREE.Mesh {
  return add(g, cached(`cyl/${key(r1, r2, h)}`, () => new THREE.CylinderGeometry(r2, r1, h, 20)), mat(color, rough, metal), x, y + h / 2, z);
}
function ball(g: G, r: number, x: number, y: number, z: number, color: string): void {
  add(g, cached(`ball/${key(r)}`, () => new THREE.IcosahedronGeometry(r, 2)), mat(color, 0.9), x, y, z);
}
/** A hollow oval vessel turned from a profile of [radius, height] in unit size: `w` x `d` plan, `h` tall, underside at `y`. */
function oval(g: G, name: string, profile: [number, number][], w: number, h: number, d: number, y: number, z: number, color: string): void {
  const geo = cached(`lathe/${name}`, () => new THREE.LatheGeometry(profile.map(([r, t]) => new THREE.Vector2(r, t)), 28));
  add(g, geo, mat(color, 0.2), 0, y, z).scale.set(w / 2, h, d / 2);
}
const BOWL: [number, number][] = [[0.55, 0], [0.5, 0.25], [0.65, 0.55], [0.95, 0.85], [1, 1], [0.82, 1], [0.68, 0.82], [0.001, 0.68]];
const BASIN: [number, number][] = [[0.001, 0], [0.7, 0], [0.9, 0.35], [1, 1], [0.9, 1], [0.78, 0.4], [0.001, 0.22]];
const chrome = (g: G, w: number, h: number, d: number, x: number, y: number, z: number) => add(g, cached(`box/${key(w, h, d)}`, () => new THREE.BoxGeometry(w, h, d)), mat(PAL.steel, 0.25, 0.8), x, y + h / 2, z);
/** A mixer tap standing at (x, y, z), its spout reaching `reach` toward the front. */
function tap(g: G, x: number, y: number, z: number, reach: number): void {
  cyl(g, 0.016, 0.014, 0.2, x, y, z, PAL.steel, 0.25, 0.8);
  chrome(g, 0.022, 0.022, reach, x, y + 0.18, z + reach / 2);
  chrome(g, 0.018, 0.035, 0.018, x, y + 0.145, z + reach - 0.009);
}
/** One cabinet door or drawer front with a bar handle. `z` is its face; the handle stands 22 mm proud of it. */
function front(g: G, w: number, h: number, x: number, y: number, z: number, color: string, handle: "top" | "left" | "right"): void {
  box(g, w - 0.006, h - 0.006, 0.018, x, y + 0.003, z - 0.009, color, 0.55, false);
  if (handle === "top") chrome(g, Math.min(0.16, w * 0.5), 0.012, 0.022, x, y + h - 0.06, z + 0.011);
  else {
    const len = Math.min(0.32, h * 0.4);
    chrome(g, 0.012, len, 0.022, x + (handle === "left" ? -1 : 1) * (w / 2 - 0.045), y + Math.max(0.04, Math.min(h - len - 0.04, 1.05 - y - len / 2)), z + 0.011);
  }
}
const modules = (w: number) => Math.max(2, Math.round(w / 0.6));

type Build = (g: G, w: number, d: number, h: number) => void;
const legs = (g: G, w: number, d: number, h: number, color: string, t = 0.04) => {
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) box(g, t, h, t, sx * (w / 2 - t), 0, sz * (d / 2 - t), color, 0.6, false);
};
const BUILD: Record<Piece["kind"], Build> = {
  sofa(g, w, d, h) {
    const arm = 0.16;
    box(g, w, 0.22, d, 0, 0.08, 0, PAL.oat); // seat base
    box(g, w, h - 0.08, 0.2, 0, 0.08, -d / 2 + 0.1, PAL.oat); // back
    for (const s of [-1, 1]) box(g, arm, 0.5, d, s * (w / 2 - arm / 2), 0.08, 0, PAL.oat); // arms
    const n = w > 2.4 ? 3 : 2;
    for (let i = 0; i < n; i++) box(g, (w - 2 * arm - 0.04) / n - 0.02, 0.14, d - 0.3, -((w - 2 * arm) / 2) + ((i + 0.5) * (w - 2 * arm)) / n, 0.3, 0.08, PAL.oat, 0.95);
    legs(g, w - 0.1, d - 0.1, 0.08, PAL.walnut, 0.05);
  },
  armchair(g, w, d, h) {
    box(g, w, 0.2, d, 0, 0.1, 0, PAL.clay);
    box(g, w, h - 0.1, 0.16, 0, 0.1, -d / 2 + 0.08, PAL.clay);
    for (const s of [-1, 1]) box(g, 0.12, 0.4, d, s * (w / 2 - 0.06), 0.1, 0, PAL.clay);
    box(g, w - 0.3, 0.1, d - 0.3, 0, 0.3, 0.06, PAL.clay, 0.95);
    legs(g, w - 0.1, d - 0.1, 0.1, PAL.walnut, 0.04);
  },
  "coffee-table"(g, w, d, h) {
    box(g, w, 0.04, d, 0, h - 0.04, 0, PAL.oak, 0.5);
    legs(g, w - 0.05, d - 0.05, h - 0.04, PAL.walnut, 0.04);
  },
  "tv-unit"(g, w, d, h) {
    box(g, w, h - 0.1, d, 0, 0.1, 0, PAL.walnut, 0.6);
    legs(g, w - 0.1, d - 0.05, 0.1, PAL.black, 0.03);
    box(g, w * 0.55, 0.65, 0.04, 0, h, -d * 0.1, PAL.black, 0.3); // screen
  },
  rug(g, w, d) {
    box(g, w, 0.008, d, 0, 0.002, 0, PAL.oat, 1, false); // border
    box(g, w - 0.2, 0.003, d - 0.2, 0, 0.01, 0, PAL.rug, 1, false);
    for (const s of [-1, 1]) {
      box(g, w - 0.36, 0.001, 0.02, 0, 0.013, s * (d / 2 - 0.19), PAL.clay, 1, false);
      box(g, 0.02, 0.001, d - 0.4, s * (w / 2 - 0.19), 0.013, 0, PAL.clay, 1, false);
    }
  },
  plant(g, w, d, h) {
    const k = Math.min(w, d) / 0.52; // the crown is 0.52 wide at full size
    cyl(g, 0.15 * k, 0.2 * k, 0.32, 0, 0, 0, PAL.clay);
    cyl(g, 0.02, 0.02, h * 0.4, 0, 0.3, 0, PAL.leaf);
    for (const [x, y, z, r] of [[0, h * 0.62, 0, 0.26], [0.06, h * 0.78, 0.04, 0.2], [-0.08, h * 0.52, -0.05, 0.18], [0.02, h * 0.9, -0.04, 0.14]]) ball(g, r * k, x * k, y, z * k, PAL.leaf);
  },
  "floor-lamp"(g, w, d, h) {
    const r = Math.min(w, d) / 2;
    cyl(g, r * 0.8, r * 0.8, 0.02, 0, 0, 0, PAL.black, 0.4);
    cyl(g, 0.01, 0.01, h - 0.3, 0, 0.02, 0, PAL.black, 0.4);
    cyl(g, r, r * 0.7, 0.28, 0, h - 0.28, 0, PAL.lamp, 0.9);
  },
  bed(g, w, d) {
    box(g, w, 0.2, d - 0.08, 0, 0.1, 0.04, PAL.walnut, 0.6); // frame
    legs(g, w - 0.1, d - 0.1, 0.1, PAL.black, 0.05);
    box(g, w - 0.06, 0.2, d - 0.14, 0, 0.28, 0.04, PAL.white, 0.95); // mattress
    box(g, w, 1.0, 0.05, 0, 0.1, -d / 2 + 0.025, PAL.walnut, 0.6); // headboard board and its padded channels
    const n = Math.max(3, Math.round(w / 0.35));
    for (let i = 0; i < n; i++) soft(g, w / n, 0.66, 0.08, -w / 2 + ((i + 0.5) * w) / n, 0.44, -d / 2 + 0.07, PAL.oat, 0.35, 0.2);
    const pw = Math.min(0.68, w / 2 - 0.08);
    for (const s of [-1, 1]) soft(g, pw, 0.17, 0.4, s * (w / 4), 0.46, -d / 2 + 0.36, PAL.white, 0.55, 1);
    const dz0 = -d / 2 + 0.6, dz1 = d / 2 - 0.01; // duvet from below the pillows to the foot
    soft(g, w, 0.17, dz1 - dz0, 0, 0.37, (dz0 + dz1) / 2, PAL.stone, 0.12, 0.3);
    soft(g, w, 0.11, 0.24, 0, 0.47, dz0 + 0.12, PAL.white, 0.15, 0.7); // turned-back edge
    soft(g, w, 0.19, d * 0.24, 0, 0.368, d / 2 - d * 0.19, PAL.navy, 0.12, 0.3); // throw: the duvet shape, a touch taller
    for (const s of [-1, 1]) soft(g, pw * 0.6, 0.14, 0.24, s * (w / 4), 0.52, -d / 2 + 0.56, s < 0 ? PAL.clay : PAL.navy, 0.5, 1); // accent cushions
  },
  bedside(g, w, d, h) {
    box(g, w, h - 0.1, d - 0.03, 0, 0.1, -0.015, PAL.oak, 0.6);
    front(g, w - 0.02, (h - 0.12) / 2, 0, 0.11 + (h - 0.12) / 2, d / 2 - 0.022, PAL.oak, "top");
    legs(g, w - 0.05, d - 0.05, 0.1, PAL.black, 0.03);
  },
  wardrobe(g, w, d, h) {
    const face = d / 2 - 0.022, n = modules(w), m = (w - 0.04) / n;
    box(g, w, h - 0.08, d - 0.04, 0, 0.08, -0.02, PAL.shadow, 0.7); // carcass: darker, so the door gaps read
    for (let i = 0; i < n; i++) front(g, m, h - 0.12, -w / 2 + 0.02 + (i + 0.5) * m, 0.1, face, PAL.stone, i % 2 || (i === n - 1) ? "left" : "right");
    box(g, w - 0.04, 0.08, d - 0.08, 0, 0, -0.04, PAL.black, 0.8, false); // plinth
  },
  counter(g, w, d, h) {
    const face = d / 2 - 0.022, n = modules(w), m = w / n, top = h - 0.04;
    box(g, w - 0.01, top - 0.1, d - 0.042, 0, 0.1, -0.021, PAL.shadow, 0.6);
    box(g, w - 0.01, 0.1, d - 0.1, 0, 0, -0.05, PAL.black, 0.8, false); // plinth
    for (let i = 0; i < n; i++) {
      const x = -w / 2 + (i + 0.5) * m;
      front(g, m, 0.17, x, top - 0.17, face, PAL.stone, "top"); // drawer
      if (i === n - 1 && n > 2) for (const y of [0.1, 0.1 + (top - 0.27) / 2]) front(g, m, (top - 0.27) / 2, x, y, face, PAL.stone, "top");
      else front(g, m, top - 0.27, x, 0.1, face, PAL.stone, i % 2 ? "left" : "right");
    }
    // worktop: four strips around the sink cut-out in the first module
    const sx = -w / 2 + m / 2, sw = Math.min(0.46, m - 0.1), sd = d - 0.24, sz = 0.02;
    const strip = (x0: number, x1: number, z0: number, z1: number) => box(g, x1 - x0, 0.04, z1 - z0, (x0 + x1) / 2, top, (z0 + z1) / 2, PAL.graphite, 0.35, false);
    strip(-w / 2, sx - sw / 2, -d / 2, d / 2);
    strip(sx + sw / 2, w / 2, -d / 2, d / 2);
    strip(sx - sw / 2, sx + sw / 2, -d / 2, sz - sd / 2);
    strip(sx - sw / 2, sx + sw / 2, sz + sd / 2, d / 2);
    chrome(g, sw, 0.004, sd, sx, top, sz); // sink floor
    for (const s of [-1, 1]) {
      chrome(g, sw + 0.03, 0.006, 0.015, sx, h - 0.002, sz + s * (sd / 2));
      chrome(g, 0.015, 0.006, sd, sx + s * (sw / 2), h - 0.002, sz);
    }
    cyl(g, 0.025, 0.025, 0.004, sx, top + 0.004, sz, PAL.graphite, 0.4);
    tap(g, sx, h, sz - sd / 2 - 0.05, 0.18);
    const hx = w / 2 - m / 2; // hob in the last module
    box(g, Math.min(0.56, m - 0.04), 0.008, d - 0.12, hx, h, 0, PAL.black, 0.15, false);
    const ring = cached("ring", () => new THREE.TorusGeometry(0.07, 0.004, 4, 28).rotateX(-Math.PI / 2));
    for (const x of [-0.13, 0.13]) for (const z of [-0.11, 0.11]) add(g, ring, mat(PAL.steel, 0.4), hx + x * Math.min(1, m / 0.6), h + 0.009, z);
  },
  "wall-cabinet"(g, w, d, h) {
    const n = modules(w), m = w / n;
    box(g, w, h, d - 0.04, 0, 1.4, -0.02, PAL.shadow, 0.6);
    for (let i = 0; i < n; i++) {
      const x = -w / 2 + (i + 0.5) * m;
      box(g, m - 0.006, h - 0.006, 0.018, x, 1.403, d / 2 - 0.031, PAL.stone, 0.55, false);
      chrome(g, 0.012, 0.14, 0.022, x + (i % 2 ? -1 : 1) * (m / 2 - 0.045), 1.45, d / 2 - 0.011);
    }
  },
  fridge(g, w, d, h) {
    const face = d / 2 - 0.022, split = h * 0.38;
    box(g, w - 0.02, h - 0.03, d - 0.07, 0, 0.03, -0.02, PAL.steel, 0.35);
    box(g, w - 0.03, 0.02, 0.002, 0, split - 0.004, face - 0.049, PAL.black, 0.8, false); // shadow gap between the doors
    box(g, w - 0.06, 0.03, d - 0.1, 0, 0, -0.03, PAL.black, 0.8, false);
    for (const [y0, y1] of [[0.04, split], [split + 0.012, h]]) {
      box(g, w - 0.02, y1 - y0, 0.05, 0, y0, face - 0.025, PAL.steel, 0.3);
      const len = Math.min(0.5, (y1 - y0) * 0.6);
      chrome(g, 0.022, len, 0.022, w / 2 - 0.08, y0 > split ? y0 + 0.08 : y1 - len - 0.08, face + 0.011);
    }
  },
  "dining-table"(g, w, d, h) {
    box(g, w, 0.04, d, 0, h - 0.04, 0, PAL.oak, 0.5);
    legs(g, w - 0.1, d - 0.1, h - 0.04, PAL.walnut, 0.06);
  },
  chair(g, w, d, h) {
    box(g, w, 0.05, d, 0, 0.44, 0, PAL.clay, 0.8);
    box(g, w, h - 0.49, 0.04, 0, 0.49, -d / 2 + 0.02, PAL.clay, 0.8);
    legs(g, w - 0.04, d - 0.04, 0.44, PAL.black, 0.03);
  },
  sideboard(g, w, d, h) {
    box(g, w, h - 0.12, d - 0.04, 0, 0.12, -0.02, PAL.walnut, 0.6);
    legs(g, w - 0.1, d - 0.05, 0.12, PAL.black, 0.03);
    for (let i = 0; i < 3; i++) front(g, (w - 0.03) / 3, h - 0.15, ((i - 1) * (w - 0.03)) / 3, 0.135, d / 2 - 0.022, PAL.oak, "top");
  },
  toilet(g, w, d) {
    const cd = Math.min(0.18, d * 0.28), bd = d - cd + 0.02, bz = d / 2 - bd / 2, bw = w * 0.92;
    box(g, w * 0.95, 0.38, cd, 0, 0.4, -d / 2 + cd / 2, PAL.white, 0.2); // cistern
    box(g, w, 0.03, cd + 0.01, 0, 0.78, -d / 2 + (cd + 0.01) / 2, PAL.white, 0.2);
    cyl(g, 0.025, 0.025, 0.008, 0, 0.81, -d / 2 + cd / 2, PAL.steel, 0.25, 0.8); // flush button
    box(g, w * 0.5, 0.4, cd, 0, 0, -d / 2 + cd / 2, PAL.white, 0.2);
    oval(g, "bowl", BOWL, bw, 0.4, bd, 0, bz, PAL.white);
    const seat = cached("seat", () => new THREE.TorusGeometry(1, 0.17, 6, 32).rotateX(-Math.PI / 2));
    add(g, seat, mat(PAL.white, 0.35), 0, 0.418, bz).scale.set(bw / 2 / 1.17, 0.11, bd / 2 / 1.17);
  },
  vanity(g, w, d, h) {
    const top = h - 0.12, face = d / 2 - 0.022;
    box(g, w, top - 0.28, d - 0.06, 0, 0.25, -0.03, PAL.walnut, 0.6); // wall hung
    for (const s of [-1, 1]) front(g, (w - 0.01) / 2, top - 0.29, (s * (w - 0.01)) / 4, 0.255, face, PAL.oak, "top");
    box(g, w, 0.03, d, 0, top - 0.03, 0, PAL.stone, 0.3);
    const bw = Math.min(0.5, w * 0.72), bd = d * 0.68;
    oval(g, "basin", BASIN, bw, 0.12, bd, top, d / 2 - bd / 2 - 0.03, PAL.white);
    tap(g, 0, top, -d / 2 + 0.06, Math.max(0.08, d * 0.3));
    box(g, w * 0.86, 0.82, 0.02, 0, 1.09, -d / 2 + 0.01, PAL.black, 0.5, false); // mirror frame
    add(g, cached(`box/${key(w * 0.86 - 0.04, 0.78, 0.006)}`, () => new THREE.BoxGeometry(w * 0.86 - 0.04, 0.78, 0.006)), mat(PAL.glass, 0.05, 0.6), 0, 1.5, -d / 2 + 0.023);
  },
  shower(g, w, d) {
    box(g, w, 0.07, d, 0, 0, 0, PAL.white, 0.25); // tray
    box(g, w - 0.1, 0.004, d - 0.1, 0, 0.07, 0, PAL.stone, 0.5, false);
    cyl(g, 0.04, 0.04, 0.004, 0, 0.074, 0, PAL.steel, 0.3, 0.8); // drain
    // glass on the front and both sides: which side meets a wall depends on the corner it was given
    const H = 1.9, y = 0.07, glass = mat(PAL.glass, 0.05, 0, 0.18);
    const pane = (pw: number, pd: number, x: number, z: number) => add(g, cached(`box/${key(pw, H, pd)}`, () => new THREE.BoxGeometry(pw, H, pd)), glass, x, y + H / 2, z);
    const fz = d / 2 - 0.025, fx = w / 2 - 0.015;
    pane(w - 0.05, 0.008, 0, fz);
    for (const s of [-1, 1]) {
      pane(0.008, d - 0.05, s * fx, 0);
      for (const z of [fz, -d / 2 + 0.015]) chrome(g, 0.025, H, 0.025, s * fx, y, z);
      chrome(g, 0.025, 0.025, d - 0.04, s * fx, y + H, -0.005);
    }
    chrome(g, w - 0.03, 0.025, 0.025, 0, y + H, fz);
    chrome(g, 0.018, H, 0.018, 0, y, fz); // door edge
    chrome(g, 0.015, 0.25, 0.022, 0.07, 0.95, fz + 0.012); // door handle
    const rz = -d / 2 + 0.035;
    cyl(g, 0.012, 0.012, 1.15, 0, 0.95, rz, PAL.steel, 0.25, 0.8); // riser, arm, head, mixer
    chrome(g, 0.022, 0.022, 0.26, 0, 2.078, rz + 0.13);
    cyl(g, 0.11, 0.11, 0.018, 0, 2.056, rz + 0.26, PAL.steel, 0.25, 0.8);
    chrome(g, 0.18, 0.06, 0.05, 0, 1.0, rz + 0.01);
  },
  desk(g, w, d, h) {
    box(g, w, 0.035, d, 0, h - 0.035, 0, PAL.oak, 0.5);
    box(g, 0.04, h - 0.035, d - 0.06, -(w / 2 - 0.05), 0, 0, PAL.walnut, 0.6);
    const uw = Math.min(0.42, w * 0.34), ux = w / 2 - uw / 2 - 0.03, uh = h - 0.085;
    box(g, uw, uh, d - 0.08, ux, 0.05, -0.02, PAL.walnut, 0.6); // drawer unit
    for (let i = 0; i < 3; i++) front(g, uw, uh / 3, ux, 0.05 + (i * uh) / 3, d / 2 - 0.04, PAL.oak, "top");
    const sw = Math.min(0.58, w * 0.5), mz = -d / 4;
    box(g, 0.2, 0.012, 0.16, 0, h, mz, PAL.graphite, 0.4, false); // monitor foot, neck, screen
    box(g, 0.03, 0.13, 0.02, 0, h, mz - 0.03, PAL.graphite, 0.4, false);
    box(g, sw, sw * 0.58, 0.022, 0, h + 0.1, mz - 0.01, PAL.black, 0.2);
    box(g, Math.min(0.4, w * 0.35), 0.015, 0.13, 0, h, d / 2 - 0.2, PAL.graphite, 0.6, false); // keyboard
  },
  shelving(g, w, d, h) {
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) box(g, 0.035, h, 0.035, sx * (w / 2 - 0.0175), 0, sz * (d / 2 - 0.0175), PAL.graphite, 0.5, false);
    const n = Math.max(2, Math.round(w / 0.45)), m = (w - 0.1) / n;
    for (let level = 0; level < 4; level++) {
      const y = 0.1 + (level * (h - 0.13)) / 3;
      box(g, w - 0.02, 0.03, d - 0.01, 0, y, 0, PAL.oak, 0.6, false);
      // a carton in most bays, none on the top shelf
      if (level < 3) for (let i = 0; i < n; i++) if ((i + level) % 3 !== 2) box(g, m * 0.82, 0.22 + 0.06 * ((i + level) % 2), d * 0.75, -w / 2 + 0.05 + (i + 0.5) * m, y + 0.03, 0, i % 2 ? PAL.oat : PAL.oak, 0.95);
    }
  },
  boxes(g, w, d, h) {
    box(g, w * 0.96, h * 0.55, d * 0.96, 0, 0, 0, PAL.oak, 0.95);
    box(g, w * 0.66, h * 0.45, d * 0.7, -w * 0.08, h * 0.55, 0, PAL.oat, 0.95);
  },
  bookcase(g, w, d, h) {
    box(g, w, h, 0.02, 0, 0, -d / 2 + 0.01, PAL.walnut, 0.7);
    for (const s of [-1, 1]) box(g, 0.03, h, d, s * (w / 2 - 0.015), 0, 0, PAL.walnut, 0.7);
    for (let i = 0; i < 6; i++) box(g, w - 0.04, 0.03, d - 0.02, 0, Math.min(h - 0.03, 0.05 + (i * (h - 0.05)) / 5), 0, PAL.oak, 0.6, false);
    for (let i = 0; i < 4; i++) box(g, (w - 0.1) * 0.6, (h / 5) * 0.65, d * 0.6, (i % 2 ? 0.15 : -0.15) * (w - 0.1), 0.08 + (i * (h - 0.05)) / 5, 0, [PAL.clay, PAL.oat, PAL.leaf, PAL.graphite][i], 0.9, false);
  },
  console(g, w, d, h) {
    box(g, w, 0.04, d, 0, h - 0.04, 0, PAL.oak, 0.5);
    legs(g, w - 0.06, d - 0.04, h - 0.04, PAL.black, 0.03);
  },
  art(g, w, d, h) {
    const y = 1.25; // hung at gallery height
    box(g, w, h, d * 0.6, 0, y, -d * 0.2, PAL.walnut, 0.6, false); // frame
    box(g, w - 0.06, h - 0.06, 0.004, 0, y + 0.03, d * 0.1 + 0.002, PAL.stone, 0.9, false);
    box(g, w * 0.45, h * 0.5, 0.004, -w * 0.12, y + h * 0.18, d * 0.1 + 0.004, PAL.clay, 0.9, false);
    box(g, w * 0.25, h * 0.35, 0.004, w * 0.2, y + h * 0.42, d * 0.1 + 0.006, PAL.navy, 0.9, false);
  },
  curtain(g, w, d, h) {
    const n = 4;
    for (let i = 0; i < n; i++) box(g, w / n, h - 0.02, d * 0.6, -w / 2 + ((i + 0.5) * w) / n, 0.02, (i % 2 ? 0.2 : -0.2) * d, PAL.oat, 1); // folds
    box(g, w, 0.025, 0.025, 0, h, 0, PAL.black, 0.4, false); // rail
  },
  pendant(g, w, d, h) {
    const r = Math.min(w, d) / 2, y = Math.min(h - 0.45, 2.0); // the shade's underside; h is the ceiling
    cyl(g, 0.006, 0.006, h - y - 0.2, 0, y + 0.2, 0, PAL.black, 0.4);
    cyl(g, r, r * 0.45, 0.2, 0, y, 0, PAL.lamp, 0.9);
    cyl(g, 0.06, 0.06, 0.025, 0, h - 0.025, 0, PAL.black, 0.4); // rose on the ceiling
    add(g, cached("bulb", () => new THREE.IcosahedronGeometry(0.045, 2)), bulb(), 0, y + 0.03, 0);
  },
  runner(g, w, d) {
    box(g, w, 0.008, d, 0, 0.002, 0, PAL.wine, 1, false);
    for (const s of [-1, 1]) box(g, w - 0.2, 0.002, 0.03, 0, 0.01, s * (d / 2 - 0.1), PAL.oat, 1, false);
  },
  stool(g, w, d, h) {
    const r = Math.min(w, d) / 2;
    cyl(g, r, r, 0.07, 0, h - 0.07, 0, PAL.clay, 0.8);
    legs(g, w * 0.7, d * 0.7, h - 0.07, PAL.black, 0.025);
  },
  island(g, w, d, h) {
    const body = d - 0.22; // the worktop overhangs the stool side
    box(g, w - 0.06, h - 0.04, body, 0, 0, -(d - body) / 2, PAL.shadow, 0.6);
    box(g, w, 0.04, d, 0, h - 0.04, 0, PAL.stone, 0.3, false);
  },
  bench(g, w, d, h) {
    box(g, w, 0.12, d, 0, h - 0.12, 0, PAL.graphite, 0.95);
    legs(g, w - 0.08, d - 0.08, h - 0.12, PAL.walnut, 0.04);
  },
  "side-table"(g, w, d, h) {
    box(g, w, 0.04, d, 0, h - 0.04, 0, PAL.oak, 0.5);
    legs(g, w - 0.08, d - 0.08, h - 0.04, PAL.walnut, 0.035);
  },
};

/** What stands on a piece's top (`top`: that surface, the model's own once one is swapped in). */
function tabletop(g: G, p: Piece, top: number): void {
  const w = p.w / 1000, d = p.d / 1000;
  const bowl = (x: number, z: number) => {
    cyl(g, 0.08, 0.13, 0.06, x, top, z, PAL.walnut, 0.5);
    for (const [dx, dz] of [[-0.04, 0], [0.04, 0.02], [0, -0.045]]) ball(g, 0.04, x + dx, top + 0.07, z + dz, PAL.clay);
  };
  if (p.kind === "dining-table") {
    box(g, w * 0.72, 0.004, 0.28, 0, top, 0, PAL.oat, 1, false); // cloth runner
    bowl(0, 0);
    const n = Math.max(1, Math.min(3, Math.floor(w / 0.56)));
    for (let i = 0; i < n; i++)
      for (const s of [-1, 1]) {
        const x = (i - (n - 1) / 2) * 0.56, z = s * (d / 2 - 0.17);
        cyl(g, 0.11, 0.13, 0.012, x, top, z, PAL.white, 0.3);
        cyl(g, 0.028, 0.034, 0.1, x + 0.17, top, z - s * 0.08, PAL.glass, 0.1);
      }
  } else if (p.kind === "counter" && modules(w) > 2) {
    const free = w - 2 * (w / modules(w)); // between the sink module and the hob module
    box(g, Math.min(0.36, free * 0.5), 0.025, 0.24, -free * 0.2, top, 0.02, PAL.oak, 0.6, false); // cutting board
    for (let i = 0; i < 3; i++) cyl(g, 0.055, 0.05, 0.14 + 0.03 * i, free * 0.05 + i * 0.13, top, -d / 2 + 0.12, i % 2 ? PAL.clay : PAL.white, 0.35);
  } else if (p.kind === "island") {
    bowl(w * 0.22, -0.08);
    box(g, 0.36, 0.025, 0.24, -w * 0.22, top, -0.08, PAL.oak, 0.6, false);
  } else if (p.kind === "bedside" || p.kind === "side-table") {
    const r = Math.min(w, d) * 0.28;
    cyl(g, r * 0.5, r * 0.4, 0.03, 0, top, 0, PAL.black, 0.4);
    cyl(g, 0.012, 0.012, 0.2, 0, top + 0.03, 0, PAL.black, 0.4);
    cyl(g, r, r * 0.7, 0.16, 0, top + 0.21, 0, PAL.lamp, 0.9);
  }
}

/** One piece in the viewer's frame: plan mm to metres, plan (x, y) to three (x, -y). `y0` is the finished floor. */
function place(g: THREE.Object3D, p: Piece, y0: number): void {
  g.position.set(p.x / 1000, y0, -p.y / 1000);
  g.rotation.y = p.rot + Math.PI / 2; // local +z (the front) to the plan direction `rot`
}

export function buildPiece(p: Piece, y0: number): G {
  const g = new THREE.Group();
  cutOwn = p.kind === "art" || p.kind === "curtain"; // wall-hung: cut with the walls
  BUILD[p.kind](g, p.w / 1000, p.d / 1000, p.h / 1000);
  tabletop(g, p, p.h / 1000);
  place(g, p, y0);
  g.userData = { decor: true, furniture: true, pieceId: p.id, kind: p.kind, source: p.source, room: p.room, piece: p }; // piece: the footprint walk mode collides with
  g.traverse((o) => {
    o.userData.decor = true;
    if (cutOwn) o.userData.cut = true;
    if (p.kind === "pendant") {
      o.layers.set(CEILING_LAYER); // drawn only while walking, like ceilings
      o.userData.overhead = true; // and left out of the open-topped light bake
      o.castShadow = false;
    }
  });
  cutOwn = false;
  return g;
}

type Caches = { mats: Map<string, THREE.MeshStandardMaterial>; geos: Map<string, THREE.BufferGeometry> };
/** Remove a parametric piece's parts. Cached geometry and materials are shared by the group's other pieces: they are freed with the group. Anything else belongs to this piece. */
function clearParts(g: G, keep: Caches): void {
  const kg = new Set(keep.geos.values()), km = new Set(keep.mats.values());
  for (const c of [...g.children]) {
    c.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh) return;
      if (!kg.has(m.geometry) && !m.userData.sharedGeometry) m.geometry.dispose(); // scanned geometry belongs to the group's Models
      for (const x of [m.material].flat()) if (!km.has(x as THREE.MeshStandardMaterial)) x.dispose();
    });
    g.remove(c);
  }
}

/** Swap parametric pieces for scanned models where one fits, and set small props on tables. Any miss leaves the parametric piece. */
export async function upgradePieces(pairs: [Piece, G][], index: readonly Entry[] | null, models: Models, keepArg?: Caches): Promise<void> {
  const keep = keepArg ?? { mats, geos };
  if (!index || models.dead) return;
  await Promise.all(
    pairs.map(async ([p, g]) => {
      const size = { w: p.w / 1000, d: p.d / 1000, h: p.h / 1000 };
      let top = size.h;
      const own = p.model ? index.find((e) => e.file === p.model && e.kind === p.kind) : undefined; // the user's pick: shown even where the proportions are off
      const pick = own ? { entry: own, fit: fitModel(p.kind, own, size) ?? ((s) => ({ sx: s, sy: s, sz: s }))(Math.min(size.w / own.w, size.d / own.d, size.h / own.h)) } : chooseModel(index, p.kind, p.id, size);
      const tpl = pick ? await models.get(pick.entry.file) : null;
      if (models.dead) return;
      ({ mats, geos } = keep); // synchronous use below: what is built now belongs to this group, not the last one built
      if (pick && tpl) {
        clearParts(g, keep);
        g.add(cloneModel(tpl, pick.fit));
        top = pick.entry.h * pick.fit.sy;
        if (p.kind === "tv-unit") box(g, size.w * 0.55, 0.65, 0.04, 0, top, -size.d * 0.1, PAL.black, 0.3); // screen, as on the parametric unit
        tabletop(g, p, top);
      }
      for (const pr of p.kind === "tv-unit" ? [] : propsFor(p.kind, p.id, size.w, size.d, index)) {
        const t = await models.get(pr.entry.file);
        if (models.dead) return;
        if (!t) continue;
        const o = cloneModel(t, { sx: pr.scale, sy: pr.scale, sz: pr.scale });
        o.position.set(pr.x, top, 0);
        g.add(o);
      }
    }),
  );
}

type Staged = { group: G; count: number; skipped: ReturnType<typeof furnish>["skipped"]; chosen: ReturnType<typeof furnish>["chosen"]; limited: number; dropped: Dropped[]; ready: Promise<void> };

/** The floor's pieces after the user's edits. */
export function furnished(floor: FloorIn, ops: readonly FurnitureOp[]) {
  const staged = furnish(floor);
  const { pieces, dropped } = ops.length ? applyFurnitureOps(staged, ops, floor.rooms, loadedIndex()) : { pieces: staged.pieces, dropped: [] };
  return { pieces, dropped, skipped: staged.skipped, chosen: staged.chosen, limited: staged.limited };
}

/** Swap in the models for `pairs`; `ready` also waits for the group's earlier batches, then reports the new meshes. */
function upgrade(group: G, pairs: [Piece, G][], onUpgraded?: () => void): Promise<void> {
  const before = (group.userData.ready as Promise<void> | undefined) ?? Promise.resolve();
  if (typeof document === "undefined") return before;
  const models = (group.userData.models ??= new Models()) as Models;
  const batch = pairs.length ? loadIndex().then((index) => upgradePieces(pairs, index, models, group.userData.caches as Caches)) : undefined;
  const ready = Promise.all([before, batch])
    .then(() => (models.dead ? undefined : onUpgraded?.())) // new meshes need the ghost state and finishes pass
    .catch(() => {}); // silent: the boxes stay
  group.userData.ready = ready;
  return ready;
}

/** Build the pieces into `group` with its own caches. */
function fill(group: G, pieces: readonly Piece[], y0: number): [Piece, G][] {
  ({ mats, geos } = group.userData.caches as Caches);
  const pairs: [Piece, G][] = pieces.map((p) => [p, buildPiece(p, y0)]);
  pairs.forEach(([, g]) => group.add(g));
  return pairs;
}

/** All furniture for a floor as one group; add it to the floor's root so offsets and ghosting follow. Scanned models arrive later and replace the boxes. */
export function buildFurniture(floor: FloorIn, y0: number, onUpgraded?: () => void, ops: readonly FurnitureOp[] = []): Staged {
  const { pieces, ...rest } = furnished(floor, ops);
  const group = new THREE.Group();
  group.name = "staged-furniture";
  group.userData = { decor: true, furniture: true, caches: { mats: new Map(), geos: new Map() } };
  const pairs = fill(group, pieces, y0);
  return { group, count: pieces.length, ...rest, ready: pairs.length ? upgrade(group, pairs, onUpgraded) : Promise.resolve() };
}

/** Apply an edited op list to a built group of the same floor: an unchanged piece keeps its meshes (and its model),
 *  a moved one only moves, and only new or reshaped ones are built. */
export function updateFurniture(group: G, floor: FloorIn, y0: number, onUpgraded?: () => void, ops: readonly FurnitureOp[] = []): Staged {
  const { pieces, ...rest } = furnished(floor, ops);
  const old = new Map(group.children.map((g) => [g.userData.pieceId as string, g as G]));
  const fresh = pieces.filter((p) => {
    const g = old.get(p.id);
    const was = g?.userData.piece as Piece | undefined;
    if (!g || !was || was.kind !== p.kind || was.model !== p.model || was.room !== p.room || was.w !== p.w || was.d !== p.d || was.h !== p.h) return true;
    old.delete(p.id);
    place(g, p, y0);
    g.userData = { ...g.userData, source: p.source, piece: p };
    return false;
  });
  old.forEach((g) => {
    clearParts(g, group.userData.caches as Caches);
    g.removeFromParent();
  });
  return { group, count: pieces.length, ...rest, ready: upgrade(group, fill(group, fresh, y0), onUpgraded) };
}

/** Free what a furniture group owns (geometries, materials, loaded models); call when its model goes away. */
export function disposeFurniture(group: THREE.Object3D): void {
  (group.userData.models as Models | undefined)?.dispose();
  // the caches too: a swapped-out piece may have left entries no mesh holds. A set, so each is freed once.
  const caches = group.userData.caches as Caches | undefined;
  const owned = new Set<{ dispose: () => void }>([...(caches?.geos.values() ?? []), ...(caches?.mats.values() ?? [])]);
  group.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    if (!m.userData.sharedGeometry) owned.add(m.geometry); // scanned geometry belongs to the group's Models
    [m.material].flat().forEach((x) => owned.add(x));
  });
  owned.forEach((x) => x.dispose());
  group.removeFromParent();
}

/** Top of the finished floor in a freshly loaded floor root (call while it sits at the origin). */
export function floorTop(root: THREE.Object3D): number {
  let top = 0;
  const box = new THREE.Box3();
  root.updateWorldMatrix(true, true);
  root.traverse((o) => {
    if ((o as THREE.Mesh).isMesh && o.userData?.type === "floor_boundary") top = Math.max(top, box.setFromObject(o).max.y);
  });
  return top;
}
