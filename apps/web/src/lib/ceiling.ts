// Staged ceilings: a cornice where wall meets ceiling, recessed lights, a dropped border with a light cove in the
// main rooms and ceiling fans, as homes of the chosen house style have them.
// Viewer-only decor derived from the canonical floor: never picked, measured, saved, exported or baked, and drawn only
// while walking, like the ceiling it hangs from.
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { distToSeg, FAN_DROP, type FloorIn, hasFans, inside, type Piece, type Pt, roomHeight, type RoomIn, type RoomType, simplify, typesOf, type WallIn } from "./furnish";
import type { TrimFloor } from "./trim";
import { CEILING_LAYER } from "./walk";

export type CeilingFloor = Pick<FloorIn, "ceiling_height" | "house_style"> & Omit<TrimFloor, "walls"> & {
  walls?: (WallIn & { id: string })[];
  ceilings?: { polygon: Pt[]; holes?: Pt[][] }[];
};
type Run = { a: Pt; b: Pt; a1: Pt; b1: Pt }; // one length of cornice: its line on the wall and the same line CORNICE.out into the room
export type RoomCeiling = { room: string; height: number; cornice: Run[]; tray: { outer: Pt[]; inner: Pt[] } | null; lights: Pt[]; fans: Pt[] };

export const CORNICE = { drop: 75, out: 60 }; // mm
export const TRAY = { width: 500, drop: 120, minHeight: 2700, minInner: 1200, cove: 45 }; // mm
export const FAN = { radius: 600, drop: FAN_DROP }; // mm
const LIGHT = { r: 45, wall: 300, pitch: 1700, max: 12, pendant: 500, fan: 850 }; // mm
/** House styles (engine `Settings.house_styles`) with a dropped border in the main rooms. */
const TRAYS = ["kerala", "indian", "gulf"];

const area = (p: Pt[]) => p.reduce((s, a, i) => s + (a[0] * p[(i + 1) % p.length][1] - p[(i + 1) % p.length][0] * a[1]), 0) / 2;
const dist = (a: Pt, b: Pt) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const toRing = (p: Pt, ring: Pt[]) => Math.min(...ring.map((a, i) => distToSeg(p, a, ring[(i + 1) % ring.length])));

/** The ring moved `d` to its left with mitred corners, vertex for vertex. */
function offset(ring: Pt[], d: number): Pt[] {
  const normal = (a: Pt, b: Pt): Pt => [-(b[1] - a[1]) / dist(a, b), (b[0] - a[0]) / dist(a, b)];
  return ring.map((p, i) => {
    const n = normal(ring[(i + ring.length - 1) % ring.length], p), m = normal(p, ring[(i + 1) % ring.length]);
    const k = d / Math.max(1 + n[0] * m[0] + n[1] * m[1], 0.2); // a needle corner is blunted
    return [p[0] + (n[0] + m[0]) * k, p[1] + (n[1] + m[1]) * k];
  });
}

/** The room drawn in by the border's width, or null where the border would close up or fold over itself. */
function trayOf(outer: Pt[]): Pt[] | null {
  const inner = offset(outer, TRAY.width);
  const ok = inner.every((p, i) => {
    const j = (i + 1) % outer.length, q = inner[j];
    const same = (q[0] - p[0]) * (outer[j][0] - outer[i][0]) + (q[1] - p[1]) * (outer[j][1] - outer[i][1]) > 0;
    return same && dist(p, q) >= TRAY.width && inside(p, outer) && toRing(p, outer) >= TRAY.width - 5;
  });
  // opposite sides stay apart: no point of one side is nearer than minInner to a side it does not touch
  const apart = inner.every((p, i) => inner.every((a, j) => j === i || (j + 1) % inner.length === i || distToSeg(p, a, inner[(j + 1) % inner.length]) >= TRAY.minInner));
  return ok && apart ? inner : null;
}

/** An even grid over the room along its longest wall, about `pitch` apart, kept `wall` clear of every wall. */
function grid(rings: Pt[][], pitch: number, wall: number): Pt[] {
  const ring = rings[0];
  const [a, b] = ring.map((p, i) => [p, ring[(i + 1) % ring.length]]).reduce((m, e) => (dist(e[0], e[1]) > dist(m[0], m[1]) ? e : m));
  const u: Pt = [(b[0] - a[0]) / dist(a, b), (b[1] - a[1]) / dist(a, b)];
  const s = ring.map((p) => p[0] * u[0] + p[1] * u[1]), t = ring.map((p) => p[1] * u[0] - p[0] * u[1]);
  const steps = (v: number[]) => {
    const lo = Math.min(...v), len = Math.max(...v) - lo, n = Math.max(1, Math.round(len / pitch));
    return Array.from({ length: n }, (_, i) => lo + ((i + 0.5) * len) / n);
  };
  return steps(s)
    .flatMap((x) => steps(t).map((y): Pt => [x * u[0] - y * u[1], x * u[1] + y * u[0]]))
    .filter((p) => inside(p, ring) && !rings.slice(1).some((h) => inside(p, h)) && rings.every((r) => toRing(p, r) >= wall));
}

export function ceilingPlan(floor: CeilingFloor, pendants: Pt[]): RoomCeiling[] {
  const full = floor.ceiling_height?.value;
  if (!full || !floor.ceilings?.length) return [];
  const covered = (p: Pt) => floor.ceilings!.some((c) => inside(p, c.polygon) && !(c.holes ?? []).some((h) => inside(p, h)));
  return floor.rooms.flatMap((room: RoomIn): RoomCeiling[] => {
    const types = typesOf(room);
    const is = (...t: RoomType[]) => types.some((x) => t.includes(x));
    const rings = [room.polygon, ...(room.holes ?? [])].filter((r) => r.length >= 3).map((r, k) => {
      const s = simplify(r);
      return area(s) > 0 === (k === 0) ? s : s.reverse(); // the room is left of every ring
    });
    // walls lower than the ceiling do not meet it: nothing to finish there
    if (!rings.length || area(rings[0]) < 1e6 || roomHeight(floor, rings[0]) < full - 1) return [];
    const plan: RoomCeiling = { room: room.id, height: full, cornice: [], tray: null, lights: [], fans: [] };
    const open = (drop: number) => floor.openings.filter((o) => o.sill_height.value + o.height.value > full - drop);
    const onEdge = (a: Pt, b: Pt, o: CeilingFloor["openings"][number]) => {
      const reach = (floor.walls?.find((w) => w.id === o.wall_id)?.thickness.value ?? 300) + 20;
      const l = dist(a, b), along = (p: Pt) => ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / l;
      const off = (p: Pt) => Math.abs((p[1] - a[1]) * (b[0] - a[0]) - (p[0] - a[0]) * (b[1] - a[1])) / l;
      const [lo, hi] = [along(o.span.start), along(o.span.end)].sort((x, y) => x - y);
      return off(o.span.start) <= reach && off(o.span.end) <= reach && hi > 0 && lo < l ? ([Math.max(0, lo), Math.min(l, hi)] as const) : null;
    };
    const whole = rings.length === 1 && offset(rings[0], 100).every(covered) && !floor.ceilings!.some((c) => (c.holes ?? []).some((h) => h.some((p) => inside(p, rings[0]))));

    const sides = rings[0].map((p, i) => [p, rings[0][(i + 1) % rings[0].length]] as const);
    if (is("living", "dining") && TRAYS.includes(floor.house_style ?? "") && full >= TRAY.minHeight && whole && !open(TRAY.drop).some((o) => sides.some(([a, b]) => onEdge(a, b, o)))) {
      const inner = trayOf(rings[0]);
      if (inner) plan.tray = { outer: rings[0], inner };
    }
    if (!plan.tray && !is("bath", "store")) {
      const high = open(CORNICE.drop);
      for (const ring of rings) {
        const near = offset(ring, CORNICE.out), probe = offset(ring, 100);
        // where each side carries a cornice; a side too short for its two mitres (a niche under 120 mm) has none
        const runs = ring.map((a, i) => {
          const j = (i + 1) % ring.length, b = ring[j], l = dist(a, b);
          const turned = (near[j][0] - near[i][0]) * (b[0] - a[0]) + (near[j][1] - near[i][1]) * (b[1] - a[1]) <= 0;
          if (turned || !covered([(probe[i][0] + probe[j][0]) / 2, (probe[i][1] + probe[j][1]) / 2])) return [];
          let keep: [number, number][] = [[0, l]];
          for (const o of high) {
            const cut = onEdge(a, b, o);
            if (cut) keep = keep.flatMap(([s, e]) => ([[s, Math.min(e, cut[0])], [Math.max(s, cut[1]), e]] as [number, number][]).filter(([x, y]) => y - x > CORNICE.out));
          }
          return keep;
        });
        ring.forEach((a, i) => {
          const j = (i + 1) % ring.length, b = ring[j], l = dist(a, b), k = (i + ring.length - 1) % ring.length;
          // two sides meet in a mitre only when both reach the corner; else the end is cut square
          const from = runs[k].some(([, e]) => e === dist(ring[k], a)), to = runs[j].some(([s]) => s === 0);
          const at = (s: number): Pt => [a[0] + ((b[0] - a[0]) * s) / l, a[1] + ((b[1] - a[1]) * s) / l];
          const n: Pt = [(-(b[1] - a[1]) / l) * CORNICE.out, ((b[0] - a[0]) / l) * CORNICE.out];
          for (const [s, e] of runs[i]) {
            const [p, q] = [at(s), at(e)];
            plan.cornice.push({ a: p, b: q, a1: s === 0 && from ? near[i] : [p[0] + n[0], p[1] + n[1]], b1: e === l && to ? near[j] : [q[0] + n[0], q[1] + n[1]] });
          }
        });
      }
    }

    const hung = pendants.filter((p) => inside(p, rings[0]));
    if (is("living", "bedroom") && hasFans(floor.house_style, full))
      plan.fans = grid(rings, 4500, FAN.radius + 200).filter((p) => covered(p) && hung.every((q) => dist(p, q) >= LIGHT.fan)).slice(0, 2);
    const free = (p: Pt) => covered(p) && hung.every((q) => dist(p, q) >= LIGHT.pendant) && plan.fans.every((q) => dist(p, q) >= LIGHT.fan);
    if (plan.tray) {
      const mid = offset(rings[0], TRAY.width / 2);
      plan.lights = mid.flatMap((a, i) => {
        const b = mid[(i + 1) % mid.length], n = Math.max(1, Math.round(dist(a, b) / LIGHT.pitch));
        return Array.from({ length: n }, (_, k): Pt => [a[0] + ((b[0] - a[0]) * k) / n, a[1] + ((b[1] - a[1]) * k) / n]);
      });
    } else if (!is("store") && !/\bstor(e|age)|\bshaft|\bduct/i.test(room.name)) { // whatever its name, a room under a ceiling is lit
      // a room too narrow for the grid's rows still gets its middle line
      for (let pitch = is("bedroom") ? 2400 : LIGHT.pitch; ; pitch *= 1.25) {
        plan.lights = grid(rings, pitch, LIGHT.wall).filter(free);
        if (plan.lights.length <= LIGHT.max) break;
      }
    }
    return [plan];
  });
}

const P = (p: Pt, y: number) => [p[0] / 1000, y, -p[1] / 1000] as const;
class Faces {
  v: number[] = [];
  c: number[] = [];
  /** A quad given in order round its edge; `alpha`: opacity at each corner. */
  quad(q: (readonly [number, number, number])[], alpha?: number[]) {
    for (const i of [0, 1, 2, 0, 2, 3]) {
      this.v.push(...q[i]);
      if (alpha) this.c.push(1, 1, 1, alpha[i]);
    }
  }
  geometry() {
    const g = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(this.v, 3));
    if (this.c.length) g.setAttribute("color", new THREE.Float32BufferAttribute(this.c, 4));
    g.computeVertexNormals();
    return g;
  }
}
// cornice section from the wall to the ceiling, in shares of out and drop: a small step, a cove, a small step
const SECTION: [number, number][] = [[0, 1], [0.16, 1], [0.16, 0.84], ...[1, 2, 3, 4].map((k): [number, number] => {
  const t = (k / 5) * (Math.PI / 2);
  return [0.16 + 0.68 * (1 - Math.cos(t)), 0.84 - 0.68 * Math.sin(t)];
}), [0.84, 0.16], [1, 0.16], [1, 0]];

// a fan blade seen from above: slim at the iron, wider outwards, its tip rounded
const blade = (() => {
  const s = new THREE.Shape(), R = FAN.radius / 1000;
  s.moveTo(0.17, -0.045);
  s.lineTo(R - 0.06, -0.068);
  s.quadraticCurveTo(R, -0.068, R, -0.01);
  s.quadraticCurveTo(R, 0.068, R - 0.07, 0.068);
  s.lineTo(0.17, 0.045);
  return s;
})();

const flat = (g: THREE.BufferGeometry) => { // bare triangles, so unlike shapes merge
  const n = g.index ? g.toNonIndexed() : g;
  if (n !== g) g.dispose();
  n.deleteAttribute("uv");
  return n;
};

/** Where the light of a room comes from while you stand in it: the middle of its downlights, under the ceiling. */
export type Lamp = { ring: Pt[]; at: [number, number, number] };
export const LAMP_DROP = 0.9; // m below the ceiling: any closer burns a white spot into it
const lampsOf = (rooms: RoomIn[], plans: RoomCeiling[], y: number): Lamp[] =>
  plans.flatMap((c) => {
    const ring = rooms.find((r) => r.id === c.room)?.polygon, from = c.lights.length ? c.lights : c.fans;
    if (!ring || !from.length) return [];
    const mid: Pt = [from.reduce((s, p) => s + p[0], 0) / from.length, from.reduce((s, p) => s + p[1], 0) / from.length];
    return [{ ring, at: [...P(inside(mid, ring) ? mid : from[0], y - LAMP_DROP)] }]; // the middle of an L can lie outside it
  });

/** The lamp of the room at (x, z), metres in the floor root's frame; null outside every ceiled room. */
export const lampAt = (ceiling: THREE.Object3D, x: number, z: number): Lamp["at"] | null =>
  (ceiling.userData.lamps as Lamp[] | undefined)?.find((l) => inside([x * 1000, -z * 1000], l.ring))?.at ?? null;

/** The staged ceiling of one floor, in the floor root's frame. `y`: the underside of its ceiling, metres. */
export function buildCeiling(floor: CeilingFloor, y: number, colour: string, pieces: Piece[]): THREE.Group {
  const group = new THREE.Group();
  group.name = "staged-ceiling";
  const plans = ceilingPlan(floor, pieces.filter((p) => p.kind === "pendant").map((p): Pt => [p.x, p.y]));
  group.userData = { decor: true, noAO: true, lamps: lampsOf(floor.rooms, plans, y) };
  const white = new Faces(), warm = new Faces(), halo = new Faces();
  const whites: THREE.BufferGeometry[] = [], lit: THREE.BufferGeometry[] = [], fans: THREE.BufferGeometry[] = [], baffles: THREE.BufferGeometry[] = [];
  const mix = (a: Pt, b: Pt, t: number): Pt => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
  for (const r of plans) {
    for (const c of r.cornice) {
      SECTION.slice(1).forEach(([o1, d1], i) => {
        const [o0, d0] = SECTION[i], y0 = y - (d0 * CORNICE.drop) / 1000, y1 = y - (d1 * CORNICE.drop) / 1000;
        white.quad([P(mix(c.a, c.a1, o0), y0), P(mix(c.b, c.b1, o0), y0), P(mix(c.b, c.b1, o1), y1), P(mix(c.a, c.a1, o1), y1)]);
      });
      // closed ends show where the cornice stops at a tall opening
      for (const [p, q] of [[c.a, c.a1], [c.b, c.b1]]) SECTION.slice(1).forEach(([o1, d1], i) => {
        const [o0, d0] = SECTION[i];
        white.quad([P(p, y), P(mix(p, q, o0), y - (d0 * CORNICE.drop) / 1000), P(mix(p, q, o1), y - (d1 * CORNICE.drop) / 1000), P(p, y)]);
      });
    }
    if (r.tray) {
      const { outer, inner } = r.tray, low = y - TRAY.drop / 1000, lip = y - TRAY.cove / 1000;
      const lipIn = offset(inner, -80), glow = offset(inner, 450); // the light sits behind the lip and washes over the ceiling
      inner.forEach((a, i) => {
        const j = (i + 1) % inner.length, b = inner[j];
        white.quad([P(outer[i], low), P(outer[j], low), P(b, low), P(a, low)]);
        white.quad([P(a, low), P(b, low), P(b, lip), P(a, lip)]);
        white.quad([P(a, lip), P(b, lip), P(lipIn[j], lip), P(lipIn[i], lip)]);
        warm.quad([P(lipIn[i], lip), P(lipIn[j], lip), P(lipIn[j], y), P(lipIn[i], y)]);
        halo.quad([P(lipIn[i], y - 0.004), P(lipIn[j], y - 0.004), P(glow[j], y - 0.004), P(glow[i], y - 0.004)], [0.85, 0.85, 0, 0]);
      });
    }
    const under = y - (r.tray ? TRAY.drop / 1000 : 0);
    for (const p of r.lights) {
      const [x, , z] = P(p, 0), R = LIGHT.r / 1000;
      whites.push(flat(new THREE.CylinderGeometry(R * 1.35, R * 1.25, 0.008, 32)).translate(x, under - 0.004, z));
      baffles.push(flat(new THREE.CylinderGeometry(R * 1.05, R * 1.05, 0.002, 32)).translate(x, under - 0.0085, z)); // the shaded ring round the lens
      for (let k = 0; k < 16; k++) { // the pool of light it leaves on the ceiling
        const at = (i: number, r: number) => [x + r * Math.cos((i * Math.PI) / 8), under - 0.002, z + r * Math.sin((i * Math.PI) / 8)] as const;
        halo.quad([at(k, R), at(k + 1, R), at(k + 1, R * 5), at(k, R * 5)], [0.45, 0.45, 0, 0]);
      }
      lit.push(flat(new THREE.CylinderGeometry(R * 0.8, R * 0.8, 0.003, 32)).translate(x, under - 0.0095, z));
    }
    for (const p of r.fans) {
      const [x, , z] = P(p, 0), h = y - FAN.drop / 1000;
      const put = (g: THREE.BufferGeometry, at: number) => fans.push(flat(g).translate(x, at, z));
      put(new THREE.CylinderGeometry(0.07, 0.035, 0.07, 20), y - 0.035); // cup against the ceiling
      put(new THREE.CylinderGeometry(0.011, 0.011, FAN.drop / 1000 - 0.05, 10), (y + h) / 2);
      put(new THREE.CylinderGeometry(0.085, 0.11, 0.06, 28), h + 0.04);
      put(new THREE.CylinderGeometry(0.11, 0.06, 0.035, 28), h - 0.008);
      for (let k = 0; k < 3; k++) {
        const turn = (g: THREE.BufferGeometry) => fans.push(flat(g).rotateX(0.2).translate(0, h + 0.022, 0).rotateY((k * 2 * Math.PI) / 3 + 0.3).translate(x, 0, z));
        turn(new THREE.ExtrudeGeometry(blade, { depth: 0.008, bevelEnabled: false, curveSegments: 10 }).rotateX(-Math.PI / 2));
        turn(new THREE.BoxGeometry(0.2, 0.012, 0.045).translate(0.18, -0.006, 0)); // the iron that carries it, from inside the motor
      }
    }
  }
  const make = (faces: Faces | null, geos: THREE.BufferGeometry[], material: () => THREE.Material) => {
    const all = [...(faces?.v.length ? [faces.geometry()] : []), ...geos];
    if (!all.length) return;
    const mesh = new THREE.Mesh(mergeGeometries(all), material());
    all.forEach((g) => g.dispose());
    mesh.userData = { decor: true, overhead: true };
    mesh.layers.set(CEILING_LAYER);
    mesh.raycast = () => {};
    group.add(mesh);
  };
  const side = THREE.DoubleSide;
  make(white, whites, () => new THREE.MeshStandardMaterial({ color: colour, roughness: 0.9, side }));
  make(warm, lit, () => new THREE.MeshBasicMaterial({ color: "#fff1d6", side }));
  make(halo, [], () => new THREE.MeshBasicMaterial({ color: "#ffe2b0", vertexColors: true, transparent: true, depthWrite: false, side }));
  make(null, baffles, () => new THREE.MeshStandardMaterial({ color: "#8f8a80", roughness: 0.6 }));
  make(null, fans, () => new THREE.MeshStandardMaterial({ color: "#6b4a35", roughness: 0.45, metalness: 0.1 }));
  return group;
}

/** The underside of a loaded floor's own ceiling, in its root's frame; null when it has none. */
export function ceilingY(root: THREE.Object3D): number | null {
  let low = Infinity;
  root.updateMatrixWorld(true);
  const back = root.matrixWorld.clone().invert();
  root.traverse((o) => {
    if (o.userData?.type !== "ceiling") return;
    low = Math.min(low, new THREE.Box3().setFromObject(o).applyMatrix4(back).min.y);
  });
  return Number.isFinite(low) ? low : null;
}
