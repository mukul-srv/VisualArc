import { readdirSync, readFileSync } from "node:fs";
import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { furnish, inside, type FloorIn, type Piece, type Pt } from "./furnish";
import { buildPiece } from "./furniture";
import { hitsAt, pushOut, resolve, solidOf, solidsOf, solidsOfGroups, type Solid } from "./furniture-collide";
import { passable } from "./tour";
import { moveWithCollision, WALK } from "./walk";

const piece = (kind: Piece["kind"], extra: Partial<Piece> = {}): Piece => ({ id: kind, room: "r", kind, x: 0, y: 0, rot: 0, w: 2000, d: 1000, h: 800, source: "defaulted", ...extra });
// plan rot 0: the width axis runs along three's z (yaw 90 deg): 2 m in z, 1 m in x
const sofa = solidOf(piece("sofa"))!;

describe("footprint", () => {
  it("is the w x d rectangle, turned by the piece's rotation", () => {
    expect(sofa.hx).toBeCloseTo(1);
    expect(sofa.hz).toBeCloseTo(0.5);
    expect(Math.abs(sofa.uz)).toBeCloseTo(1); // width along z at rot 0
    const turned = solidOf(piece("sofa", { rot: Math.PI / 2 }))!;
    expect(Math.abs(turned.ux)).toBeCloseTo(1);
  });
  it("blocks every kind of at least 400 mm, but not rugs, runners, wall art, curtains or pendants", () => {
    for (const k of ["sofa", "bed", "wardrobe", "counter", "dining-table", "chair", "plant", "coffee-table", "fridge"] as const) expect(solidOf(piece(k, { h: 600 }))).not.toBeNull();
    for (const k of ["rug", "runner", "shower"] as const) expect(solidOf(piece(k, { h: 10 }))).toBeNull();
    for (const k of ["art", "curtain", "pendant"] as const) expect(solidOf(piece(k, { h: 2300 }))).toBeNull();
    expect(solidOf(piece("sofa", { h: 399 }))).toBeNull();
  });
  it("hangs a wall cabinet at 1.4 m: low probes pass under it, the high ones hit", () => {
    const c = solidOf(piece("wall-cabinet", { h: 700 }), 0.1)!;
    expect([c.y0, c.y1]).toEqual([1.5, 2.2]);
    expect(hitsAt(c, 0)).toBe(true); // 0.1 + ... the 1.6 and 1.75 probes are inside 1.5-2.2
    expect(hitsAt({ ...c, y0: 1.9, y1: 2.6 }, 0)).toBe(false);
    expect(hitsAt(sofa, 3)).toBe(false); // another floor, 3 m up
  });
  it("is the same for the same input", () => {
    const ps = [piece("bed", { x: 100, y: -300, rot: 1 }), piece("sofa", { x: 4000, y: 2000, rot: 2 })];
    expect(solidsOf(ps, 0.2)).toEqual(solidsOf(ps, 0.2));
  });
  it("agrees with the placed mesh group (world transform)", () => {
    const p = piece("sofa", { x: 1500, y: 2500, rot: 0.7 });
    const parent = new THREE.Group();
    parent.add(buildPiece(p, 0.05));
    const [fromGroup] = solidsOfGroups([parent]);
    const plan = solidOf(p, 0.05)!;
    for (const k of Object.keys(plan) as (keyof Solid)[]) expect(fromGroup[k]).toBeCloseTo(plan[k], 6);
  });
});

describe("circle against a rotated rectangle", () => {
  const r = WALK.furnitureRadius;
  it("is clear beyond the radius and pushed out along the normal inside it", () => {
    expect(pushOut(sofa, 0.5 + r + 0.01, 0, r)).toBeNull();
    const [dx, dz] = pushOut(sofa, 0.5 + r - 0.1, 0.2, r)!;
    expect(dx).toBeCloseTo(0.1);
    expect(dz).toBeCloseTo(0);
  });
  it("pushes out of a corner radially", () => {
    const [dx, dz] = pushOut(sofa, 0.5 + 0.1, 1 + 0.1, r)!;
    expect(Math.hypot(dx, dz)).toBeCloseTo(r - Math.hypot(0.1, 0.1));
    expect(dx).toBeGreaterThan(0);
    expect(dz).toBeGreaterThan(0);
  });
  it("pushes a centre inside the piece out through the nearest face", () => {
    const p = { x: 0.3, z: 0 };
    expect(resolve(p, [sofa], 0)).toBe(true);
    expect(p.x).toBeCloseTo(0.5 + r);
  });
  it("works for any rotation", () => {
    const s = solidOf(piece("sofa", { rot: 0.6 }))!;
    const v: [number, number] = [-s.uz, s.ux];
    const dist = s.hz + r - 0.05; // 5 cm into the circle's reach along the depth axis
    const p = { x: v[0] * dist, z: v[1] * dist };
    resolve(p, [s], 0);
    expect(p.x * v[0] + p.z * v[1]).toBeCloseTo(s.hz + r);
  });
  it("ignores solids the body passes over or under", () => {
    const p = { x: 0.6, z: 0 };
    expect(resolve(p, [{ ...sofa, y0: 1.9, y1: 2.5 }], 0)).toBe(false);
    expect(p.x).toBe(0.6);
  });
});

describe("walking into furniture", () => {
  const walk = (dx: number, dz: number, solids: Solid[]) => {
    const pos = new THREE.Vector3(2, 0, 0);
    moveWithCollision(pos, new THREE.Vector2(dx, dz), 0, [], (p) => resolve(p, solids, 0));
    return pos;
  };
  it("stops at the surface (not through it)", () => {
    const pos = walk(-3, 0, [sofa]);
    expect(pos.x).toBeCloseTo(0.5 + WALK.furnitureRadius, 1);
  });
  it("slides along the piece when walking at it aslant", () => {
    const pos = walk(-1.5, 1, [sofa]);
    expect(pos.x).toBeGreaterThanOrEqual(0.5 + WALK.furnitureRadius - 1e-6);
    expect(pos.z).toBeGreaterThan(0.9); // the sideways part of the move still counts
  });
  it("walks freely with no solids", () => {
    expect(walk(-3, 0, []).x).toBeCloseTo(-1);
  });
  it("costs little per frame over 60 pieces", () => {
    const many = Array.from({ length: 60 }, (_, i) => solidOf(piece("sofa", { x: (i % 10) * 3000 + 20000, y: Math.floor(i / 10) * 3000 }))!);
    const p = { x: 0, z: 0 };
    const t = performance.now();
    for (let i = 0; i < 20000; i++) resolve(p, many, 0);
    expect((performance.now() - t) / 20000).toBeLessThan(0.1); // ms per resolve, far under a frame
  });
});

// every door of a furnished fixture room can be reached by a walker circle, the walk the furnisher keeps clear
// a table and a chair side by side: the gap is the only thing that decides whether the walker passes
describe("gaps between pieces", () => {
  // two blocks side by side along three's x, `gap` apart (a table top and a chair body); the walker crosses between them along z
  const X = -Math.PI / 2; // plan rot that lays the width axis along three's x
  const pair = (gap: number): Solid[] => {
    const table = solidOf(piece("dining-table", { w: 1600, d: 900, h: 750, rot: X }))!;
    const chair = solidOf(piece("chair", { w: 450, d: 450, h: 850, rot: X }))!;
    return [table, { ...chair, x: table.x + table.hx + gap + chair.hx, z: table.z }];
  };
  const gapMid = (g: Solid[]) => g[0].x + g[0].hx + (g[1].x - g[1].hx - g[0].x - g[0].hx) / 2;
  const crossGap = (solids: Solid[]) => {
    const t = solids[0];
    const pos = new THREE.Vector3(gapMid(solids), 0, t.z - t.hz - 1);
    for (let i = 0; i < 400; i++) moveWithCollision(pos, new THREE.Vector2(0, 0.02), 0, [], (p) => resolve(p, solids, 0));
    return pos.z - (t.z + t.hz);
  };
  it("passes end to end through a 0.45 m clear gap", () => expect(crossGap(pair(0.45))).toBeGreaterThan(0.5));
  it("is blocked by a 0.30 m gap", () => expect(crossGap(pair(0.3))).toBeLessThan(0));
  it("is the same on every run", () => expect(crossGap(pair(0.45))).toBe(crossGap(pair(0.45))));
  it("lets a chair tucked under a table top pass, but not the table", () => {
    const table = piece("dining-table", { x: 0, y: 0 });
    const tucked = piece("chair", { id: "c1", x: 0, y: 300, w: 450, d: 450 });
    const beside = piece("chair", { id: "c2", x: 0, y: 3000, w: 450, d: 450 });
    expect(solidsOf([table, tucked]).length).toBe(1);
    expect(solidsOf([table, beside]).length).toBe(2); // a chair clear of the table blocks its own body
  });
  it("does not trap a walker pressed into the pinch between two pieces", () => {
    const solids = pair(0.3);
    const t = solids[0];
    const pos = new THREE.Vector3(gapMid(solids) + 0.1, 0, t.z - t.hz - 1);
    for (let i = 0; i < 200; i++) moveWithCollision(pos, new THREE.Vector2(-0.003, 0.02), 0, [], (p) => resolve(p, solids, 0));
    expect(Number.isFinite(pos.x + pos.z)).toBe(true);
    expect(solids.every((s) => !pushOut(s, pos.x, pos.z, WALK.furnitureRadius - 1e-3))).toBe(true); // out of both
    const z = pos.z;
    moveWithCollision(pos, new THREE.Vector2(0, -0.3), 0, [], (p) => resolve(p, solids, 0));
    expect(pos.z).toBeLessThan(z); // and free to back out
  });
});

describe("footprint of a placed mesh", () => {
  it("is the mesh bounds, not the catalogue size", () => {
    const parent = new THREE.Group();
    const g = buildPiece(piece("dining-table", { x: 1000, y: 500, rot: 0.4, w: 1600, d: 900, h: 750 }), 0);
    parent.add(g);
    // a model swapped in that is smaller than w x d
    g.clear();
    const m = new THREE.Mesh(new THREE.BoxGeometry(1, 0.7, 0.5));
    m.position.set(0.2, 0.35, 0);
    g.add(m);
    const [s] = solidsOfGroups([parent]);
    expect([s.hx, s.hz]).toEqual([0.5, 0.25]);
    const w = new THREE.Vector3();
    m.getWorldPosition(w);
    expect([s.x, s.z].map((v) => +v.toFixed(6))).toEqual([w.x, w.z].map((v) => +v.toFixed(6)));
  });
});

describe("doors stay reachable in furnished rooms", () => {
  const dir = new URL("../../../../fixtures/expected/", import.meta.url);
  type Canon = FloorIn & { openings: (FloorIn["openings"][number] & { sill_height?: { value: number } | null; height?: { value: number } | null })[] };
  const floors = readdirSync(dir)
    .filter((f) => f.endsWith(".canonical.json"))
    .flatMap((f) => (JSON.parse(readFileSync(new URL(f, dir), "utf8")).buildings[0].floors as Canon[]).map((fl, i) => [`${f}#${i}`, fl] as const));
  const totals: number[] = [];
  const CELL = 100, R = WALK.radius * 1000;
  const dseg = (p: Pt, a: Pt, b: Pt) => {
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1)));
    return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
  };

  // two rooms of 4 x 5 m and 3 x 3 m joined by a 900 mm door, plus a 900 mm door outside
  const doors = (x: number, y: number, vertical = false): Canon["openings"][number] => ({ kind: "door", span: { start: [x, y], end: vertical ? [x, y + 900] : [x + 900, y] }, width: { value: 900 }, sill_height: { value: 0 }, height: { value: 2100 } });
  const synthetic: Canon = {
    rooms: [
      { id: "a", name: "Living", polygon: [[0, 0], [4000, 0], [4000, 5000], [0, 5000]] },
      { id: "b", name: "Bedroom", polygon: [[4100, 0], [7100, 0], [7100, 3000], [4100, 3000]] },
    ],
    openings: [doors(4000, 400, true), doors(1000, 5000), doors(7100, 1000, true)],
  };
  it.each([...floors, ["two rooms", synthetic] as const])("%s", (_, fixture) => {
    let floor = fixture;
    // fixture room names are plain, so each room is staged as the next type in turn (the user's "Furnish as" choice)
    const types = ["living", "bedroom", "kitchen", "dining", "study", "hall", "bath"] as const;
    floor = { ...floor, rooms: floor.rooms.map((r, i) => ({ ...r, as: types[i % types.length] })) };
    const solids = solidsOf(furnish(floor).pieces);
    let checked = 0;
    for (const room of floor.rooms) {
      const xs = room.polygon.map((p) => p[0]), ys = room.polygon.map((p) => p[1]);
      const x0 = Math.min(...xs), y0 = Math.min(...ys);
      const nx = Math.ceil((Math.max(...xs) - x0) / CELL) + 1, ny = Math.ceil((Math.max(...ys) - y0) / CELL) + 1;
      const rings = [room.polygon, ...(room.holes ?? [])];
      const free = new Uint8Array(nx * ny);
      for (let i = 0; i < free.length; i++) {
        const p: Pt = [x0 + (i % nx) * CELL, y0 + Math.floor(i / nx) * CELL];
        if (!inside(p, room.polygon) || (room.holes ?? []).some((h) => inside(p, h))) continue;
        if (rings.some((ring) => ring.some((a, k) => dseg(p, a, ring[(k + 1) % ring.length]) < R))) continue;
        const at = { x: p[0] / 1000, z: -p[1] / 1000 };
        free[i] = solids.some((s) => hitsAt(s, 0) && pushOut(s, at.x, at.z, WALK.furnitureRadius)) ? 0 : 1;
      }
      // components of free cells (8-neighbour)
      const comp = new Int32Array(free.length).fill(-1);
      let n = 0;
      for (let s = 0; s < free.length; s++) {
        if (!free[s] || comp[s] >= 0) continue;
        const stack = [s];
        comp[s] = n;
        while (stack.length) {
          const i = stack.pop()!;
          for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
            const ax = (i % nx) + dx, ay = Math.floor(i / nx) + dy, j = ay * nx + ax;
            if (ax < 0 || ay < 0 || ax >= nx || ay >= ny || !free[j] || comp[j] >= 0) continue;
            comp[j] = n;
            stack.push(j);
          }
        }
        n++;
      }
      if (!n) continue;
      const size = Array.from({ length: n }, (_, c) => comp.filter((x) => x === c).length);
      const main = size.indexOf(Math.max(...size));
      for (const o of floor.openings) {
        if (!passable(o as never)) continue;
        const mid: Pt = [(o.span.start[0] + o.span.end[0]) / 2, (o.span.start[1] + o.span.end[1]) / 2];
        // a door belongs to the room when a cell of it lies within 800 mm of the aperture
        const near = [...free.keys()].filter((i) => free[i] && Math.hypot(x0 + (i % nx) * CELL - mid[0], y0 + Math.floor(i / nx) * CELL - mid[1]) < 800);
        if (!near.length) continue; // not this room's door, or no standing room by it at all (walls: not furniture)
        checked++;
        expect(near.some((i) => comp[i] === main), `door at ${mid} in ${room.name}`).toBe(true);
      }
    }
    totals.push(checked);
  });
  it("checks doors", () => expect(totals.reduce((a, b) => a + b)).toBeGreaterThan(5));
});
