// What a finished roof carries: rainwater pipes from the gutter (or the flat roof's edge) down the walls, and the
// water tank of a South Asian or Gulf house. Viewer-only decor derived from the canonical floors: never picked,
// measured, saved or exported. A pipe is drawn only where it has a wall behind it and nothing in its way.
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { inside, type Pt } from "./furnish";

type Value = { value: number };
type Line = { start: Pt; end: Pt };
export type DecorRoof = {
  kind: string; polygon: Pt[]; base_elevation?: Value | null; thickness?: Value | null; parapet_height?: Value | null; overhang?: Value | null; edge_thickness?: Value | null; pitch?: Value | null;
  ridge_axis?: "x" | "y" | null; ridge_deg?: number | null; rise_deg?: number | null; deck_opening?: Pt[] | null; holes?: Pt[][];
  cabin?: { polygon: Pt[]; height: Value; roof_thickness: Value } | null;
};
export type DecorFloor = {
  roofs?: DecorRoof[]; elevation: Value; house_style?: string; rooms: { polygon: Pt[] }[]; openings: { span: Line }[];
  walls?: { centreline: Line; thickness?: Value | null }[]; balconies?: { polygon: Pt[]; canopy?: { polygon: Pt[] } | null }[];
};
/** A floor of the building: its canonical floor, plan offset (mm) and height in the building (mm). */
export type Level = { id: string | null; floor: DecorFloor; offset: { x: number; y: number }; elevation: number };
/** One pipe on one floor, in that floor's plan: `out` points away from the wall, `inlet` is the way in at its top. */
export type Pipe = { at: Pt; out: Pt; z0: number; z1: number; shoe: boolean; inlet: { gutter: number; z: number } | "hopper" | null };
export type Tank = { at: Pt; z: number; r: number; h: number; stand: number };

// mm. The gutter figures follow the engine's Settings.roof_gutter_* (width, height, drop below the roof's edge)
const PIPE = { r: 45, corner: 220, step: 300, slide: 5, clear: 450, reach: 450, area: 45e6, min: 2, max: 6, apart: 2500 };
const OFF = { pitched: 100, flat: 150 }; // pipe centre to wall outline: the flat roof's drip course stands proud
const GUTTER = { w: 120, h: 100, drop: 15 };
export const TANK = { r: 675, h: 1450, min: 450, edge: 250, stand: 450 };
const TANKED = ["indian", "gulf"];

const sub = (a: Pt, b: Pt): Pt => [a[0] - b[0], a[1] - b[1]];
const along = (p: Pt, d: Pt, s: number): Pt => [p[0] + d[0] * s, p[1] + d[1] * s];
const gap = (p: Pt, a: Pt, b: Pt) => {
  const d = sub(b, a), n = d[0] * d[0] + d[1] * d[1];
  const t = n ? Math.max(0, Math.min(1, ((p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]) / n)) : 0;
  return Math.hypot(p[0] - a[0] - d[0] * t, p[1] - a[1] - d[1] * t);
};
const edgeGap = (p: Pt, ring: Pt[]) => Math.min(...ring.map((a, i) => gap(p, a, ring[(i + 1) % ring.length])));
const ccw = (ring: Pt[]) => (ring.reduce((s, a, i) => s + a[0] * ring[(i + 1) % ring.length][1] - ring[(i + 1) % ring.length][0] * a[1], 0) < 0 ? [...ring].reverse() : ring);
const flat = (r: DecorRoof) => r.kind === "flat" || r.kind === "terrace";

/** Whether the roof drains over this edge (`out`: its outward direction). */
function drains(r: DecorRoof, out: Pt): boolean {
  if (r.kind === "gable") {
    const deg = r.ridge_deg ?? (r.ridge_axis === "y" ? 90 : 0), a = (deg * Math.PI) / 180;
    return Math.abs(out[0] * Math.cos(a) + out[1] * Math.sin(a)) < 0.05;
  }
  if (r.kind === "shed") {
    const a = ((r.rise_deg ?? 0) * Math.PI) / 180;
    return out[0] * Math.cos(a) + out[1] * Math.sin(a) < -0.95;
  }
  return true;
}

/** How a pipe at `p` meets a floor: on a wall's outer face, over the floor's own roof, or in the way of something. */
function meets(f: DecorFloor, p: Pt): "wall" | "roof" | "no" {
  if (f.rooms.some((r) => inside(p, r.polygon))) return "roof";
  let face = Infinity;
  for (const w of f.walls ?? []) face = Math.min(face, gap(p, w.centreline.start, w.centreline.end) - (w.thickness?.value ?? 0) / 2);
  if (face < 0) return "roof";
  if (face < PIPE.r || face > PIPE.reach) return "no";
  if (f.openings.some((o) => gap(p, o.span.start, o.span.end) < PIPE.clear)) return "no";
  const out = (f.balconies ?? []).flatMap((b) => [b.polygon, ...(b.canopy ? [b.canopy.polygon] : [])]).filter((b) => b.length > 2);
  return out.some((b) => inside(p, b) || edgeGap(p, b) < 2 * PIPE.r) ? "no" : "wall";
}

/** The pipes of a building, floor by floor. `levels` from the lowest up. */
export function pipesOf(levels: Level[]): Map<Level, Pipe[]> {
  const out = new Map<Level, Pipe[]>(levels.map((l) => [l, []]));
  levels.forEach((l, i) => {
    const own = l.floor.elevation.value;
    const lower = levels.slice(0, i).filter((x) => x.elevation > -1000).reverse(); // a cellar has no outside wall
    for (const r of l.floor.roofs ?? []) {
      if (!r.base_elevation || r.polygon.length < 3) continue;
      const ring = ccw(r.polygon), base = r.base_elevation.value, o = r.overhang?.value ?? 0;
      const found: { runs: [Level, Pipe][]; at: Pt }[] = [];
      ring.forEach((a, k) => {
        const b = ring[(k + 1) % ring.length], d = sub(b, a), len = Math.hypot(...d);
        if (len < 2 * PIPE.corner) return;
        const u: Pt = [d[0] / len, d[1] / len], n: Pt = [u[1], -u[0]];
        if (!drains(r, n)) return;
        const off = flat(r) ? OFF.flat : OFF.pitched;
        for (const [from, dir] of [[a, 1], [b, -1]] as [Pt, number][]) {
          for (let s = 0; s < PIPE.slide && PIPE.corner + s * PIPE.step < len / 2 + 1; s++) {
            const at = along(along(from, u, dir * (PIPE.corner + s * PIPE.step)), n, off);
            if (meets(l.floor, at) !== "wall" || (l.floor.roofs ?? []).some((q) => q !== r && inside(at, q.polygon))) continue;
            const eave = base - o * Math.tan(((r.pitch?.value ?? 0) * Math.PI) / 180) + (r.edge_thickness?.value ?? 150) - GUTTER.drop - GUTTER.h;
            const inlet = flat(r) ? "hopper" as const : { gutter: o + GUTTER.w / 2 - off, z: eave };
            const runs: [Level, Pipe][] = [[l, { at, out: n, z0: own, z1: flat(r) ? base + (r.thickness?.value ?? 200) - 60 : eave - 60 - Math.max(0, o + GUTTER.w / 2 - off) * 0.25, shoe: true, inlet }]];
            let ok = true, upper = l;
            for (const low of lower) {
              const p: Pt = [at[0] + l.offset.x - low.offset.x, at[1] + l.offset.y - low.offset.y];
              const how = meets(low.floor, p);
              if (how === "roof") break; // it empties onto the roof below
              if (how === "no") {
                ok = false;
                break;
              }
              runs.at(-1)![1].shoe = false;
              const z = low.floor.elevation.value;
              runs.push([low, { at: p, out: n, z0: z, z1: z + upper.elevation - low.elevation, shoe: true, inlet: null }]);
              upper = low;
            }
            if (!ok) continue;
            found.push({ runs, at });
            break;
          }
        }
      });
      const area = Math.abs(ring.reduce((s, a, k) => s + a[0] * ring[(k + 1) % ring.length][1] - ring[(k + 1) % ring.length][0] * a[1], 0)) / 2;
      const want = Math.max(PIPE.min, Math.min(PIPE.max, Math.ceil(area / PIPE.area)));
      const taken: typeof found = [];
      while (taken.length < want) { // the next pipe is the one farthest from those already there
        const room = (c: (typeof found)[number]) => (taken.length ? Math.min(...taken.map((t) => Math.hypot(...sub(t.at, c.at)))) : 1e9);
        const next = found.filter((c) => !taken.includes(c)).sort((x, y) => room(y) - room(x))[0];
        if (!next || room(next) < PIPE.apart) break;
        taken.push(next);
      }
      taken.forEach((c) => c.runs.forEach(([lv, p]) => out.get(lv)!.push(p)));
    }
  });
  return out;
}

/** The water tank: over the stair cabin, else on the deck of the highest flat roof, clear of its edge and stairwell. */
export function tankOf(levels: Level[]): { level: Level; tank: Tank } | null {
  const level = [...levels].reverse().find((l) => l.floor.roofs?.some((r) => r.kind === "flat" && r.base_elevation));
  if (!level || !TANKED.includes(level.floor.house_style ?? "")) return null;
  const size = (r: DecorRoof) => Math.abs(ccw(r.polygon).reduce((s, a, i, p) => s + a[0] * p[(i + 1) % p.length][1] - p[(i + 1) % p.length][0] * a[1], 0));
  const r = level.floor.roofs!.filter((x) => x.kind === "flat" && x.base_elevation).sort((a, b) => Number(!!b.cabin) - Number(!!a.cabin) || size(b) - size(a))[0];
  const deck = r.base_elevation!.value + (r.thickness?.value ?? 200);
  const mid = (ring: Pt[]): Pt => [0, 1].map((k) => (Math.min(...ring.map((p) => p[k])) + Math.max(...ring.map((p) => p[k]))) / 2) as Pt;
  if (r.cabin) {
    const at = mid(r.cabin.polygon), radius = Math.min(TANK.r, inside(at, r.cabin.polygon) ? edgeGap(at, r.cabin.polygon) - 100 : 0);
    if (radius >= TANK.min) return { level, tank: { at, z: deck + r.cabin.height.value + r.cabin.roof_thickness.value, r: radius, h: TANK.h * Math.min(1, radius / 550), stand: 150 } };
  }
  // in a corner of the deck, inside the parapet
  const ring = ccw(r.polygon), need = TANK.r + 150 + TANK.edge;
  const keep = [r.deck_opening, r.cabin?.polygon, ...(r.holes ?? [])].filter((x): x is Pt[] => !!x?.length);
  for (const a of [...ring].sort((p, q) => q[1] - p[1] || p[0] - q[0])) {
    for (const [sx, sy] of [[1, -1], [-1, -1], [1, 1], [-1, 1]]) {
      const at: Pt = [a[0] + sx * need, a[1] + sy * need];
      if (inside(at, ring) && edgeGap(at, ring) >= need - 1 && keep.every((h) => !inside(at, h) && edgeGap(at, h) > need)) return { level, tank: { at, z: deck, r: TANK.r, h: TANK.h, stand: TANK.stand } };
    }
  }
  return null;
}

/** The roof decor of one floor as a group in its root's frame; null when it carries none. */
export function buildRoofDecor(levels: Level[], id: string | null, colour: string): THREE.Group | null {
  const level = levels.find((l) => l.id === id);
  if (!level) return null;
  const pipes = pipesOf(levels).get(level)!, water = tankOf(levels);
  const P = (p: Pt, z: number) => new THREE.Vector3(p[0] / 1000, z / 1000, -p[1] / 1000);
  const metal: THREE.BufferGeometry[] = [], tank: THREE.BufferGeometry[] = [], stand: THREE.BufferGeometry[] = [], lid: THREE.BufferGeometry[] = [];
  const box = (into: THREE.BufferGeometry[], p: Pt, out: Pt, [w, d, h]: number[], z: number) => { // w along the wall, d out of it
    const c = P(p, z + h / 2);
    into.push(new THREE.BoxGeometry(w / 1000, h / 1000, d / 1000).rotateY(Math.atan2(out[1], out[0]) + Math.PI / 2).translate(c.x, c.y, c.z).toNonIndexed());
  };
  for (const p of pipes) {
    const path: THREE.Vector3[] = [];
    if (p.inlet && p.inlet !== "hopper") {
      const g = along(p.at, p.out, p.inlet.gutter);
      path.push(P(g, p.inlet.z + 8), P(g, p.inlet.z - 60));
    }
    path.push(P(p.at, p.z1));
    if (p.shoe) path.push(P(p.at, p.z0 + 260), P(along(p.at, p.out, 110), p.z0 + 150));
    else path.push(P(p.at, p.z0));
    path.slice(1).forEach((q, i) => { // straight lengths with a ball at each bend: no twisted tube at the corners
      const d = q.clone().sub(path[i]), len = d.length();
      const g = new THREE.CylinderGeometry(PIPE.r / 1000, PIPE.r / 1000, len, 16);
      g.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), d.normalize()));
      const c = path[i].clone().add(q).multiplyScalar(0.5);
      metal.push(g.translate(c.x, c.y, c.z).toNonIndexed());
      if (i + 2 < path.length) metal.push(new THREE.SphereGeometry(PIPE.r / 1000, 16, 10).translate(q.x, q.y, q.z).toNonIndexed());
    });
    if (p.inlet === "hopper") { // the outlet it drains: a grating on the deck, just inside the parapet
      const c = P(along(p.at, p.out, -OFF.flat - 300), p.z1 + 60);
      lid.push(new THREE.CylinderGeometry(0.1, 0.11, 0.024, 20).translate(c.x, c.y + 0.012, c.z).toNonIndexed());
    }
    if (p.inlet === "hopper") box(metal, along(p.at, p.out, -38), p.out, [220, 225, 200], p.z1 - 20); // its back is on the wall
    const span = p.z1 - p.z0 - 500, n = Math.max(1, Math.round(span / 1500));
    for (let k = 0; k <= n; k++) { // brackets: a collar and a foot on the wall
      const z = p.z0 + 330 + (span * k) / n, c = P(p.at, z);
      metal.push(new THREE.CylinderGeometry((PIPE.r + 7) / 1000, (PIPE.r + 7) / 1000, 0.035, 16).translate(c.x, c.y, c.z).toNonIndexed());
      box(metal, along(p.at, p.out, -PIPE.r - 25), p.out, [40, 70, 35], z - 17);
    }
  }
  if (water?.level === level) {
    const t = water.tank, foot = t.z + t.stand, r = t.r, c = P(t.at, foot);
    if (t.stand > 200) {
      const q = r * 0.72;
      for (const [x, y] of [[q, q], [-q, q], [q, -q], [-q, -q]]) box(stand, [t.at[0] + x, t.at[1] + y], [0, 1], [200, 200, t.stand - 100], t.z);
      box(stand, t.at, [0, 1], [2 * r + 150, 2 * r + 150, 100], foot - 100);
    } else box(stand, t.at, [0, 1], [2 * r + 60, 2 * r + 60, t.stand], t.z);
    const ribs = 6, body = t.h * 0.78, pts: [number, number][] = [[0, 0], [r * 0.97, 0]];
    for (let k = 0; k < ribs; k++) {
      const z = (body * k) / ribs, w = body / ribs;
      pts.push([r * 0.97, z + w * 0.15], [r, z + w * 0.3], [r, z + w * 0.7], [r * 0.97, z + w * 0.85]);
    }
    pts.push([r * 0.97, body], [r * 0.86, body + t.h * 0.07], [r * 0.6, body + t.h * 0.13], [r * 0.3, body + t.h * 0.15], [0, body + t.h * 0.15]);
    const lathe = (into: THREE.BufferGeometry[], line: [number, number][]) => into.push(new THREE.LatheGeometry(line.map(([x, y]) => new THREE.Vector2(x / 1000, y / 1000)), 40).translate(c.x, c.y, c.z).toNonIndexed());
    lathe(tank, pts);
    const top = body + t.h * 0.145;
    lathe(lid, [[r * 0.33, top], [r * 0.33, top + 55], [r * 0.29, top + 75], [0, top + 80]]);
    // the outlet: a stub out of the foot of the tank and a drop to the deck
    const px = r + 70, tube = (len: number) => new THREE.CylinderGeometry(0.025, 0.025, len / 1000, 12);
    if (t.stand > 200) {
      const out = P([t.at[0] + px - 60, t.at[1]], foot + 120), drop = P([t.at[0] + px, t.at[1]], t.z + (t.stand + 120) / 2);
      lid.push(tube(120).rotateZ(Math.PI / 2).translate(out.x, out.y, out.z).toNonIndexed(), tube(t.stand + 170).translate(drop.x, drop.y + 0.025, drop.z).toNonIndexed());
    }
  }
  const group = new THREE.Group();
  group.name = "staged-roof";
  group.userData = { decor: true };
  const make = (geos: THREE.BufferGeometry[], material: THREE.MeshStandardMaterialParameters) => {
    if (!geos.length) return;
    const mesh = new THREE.Mesh(mergeGeometries(geos), new THREE.MeshStandardMaterial(material));
    geos.forEach((g) => g.dispose());
    mesh.userData = { decor: true, type: "roof_decor", cut: true };
    mesh.castShadow = mesh.receiveShadow = true;
    mesh.raycast = () => {};
    group.add(mesh);
  };
  make(metal, { color: colour, roughness: 0.45 });
  make(tank, { color: "#eef0ee", roughness: 0.5 });
  make(lid, { color: "#3b3f42", roughness: 0.55 });
  make(stand, { color: "#cfc9bd", roughness: 0.9 });
  return group.children.length ? group : null;
}
