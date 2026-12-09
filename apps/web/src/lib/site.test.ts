import { expect, test } from "vitest";
import { boundaryOf, circlesOf, layoutOf, pickEntrance, plotOf, seedOf, setbackFor, SITE, type Rect } from "./site";

const foot: Rect = { x0: 0, z0: -8, x1: 12, z1: 0 };
const inRect = (r: Rect, x: number, z: number) => x >= r.x0 && x <= r.x1 && z >= r.z0 && z <= r.z1;

test("plot is the footprint plus a clamped setback", () => {
  const p = plotOf(foot);
  expect(setbackFor(foot)).toBe(4);
  expect(p).toEqual({ x0: -4, z0: -12, x1: 16, z1: 4 });
  expect(setbackFor({ x0: 0, z0: 0, x1: 100, z1: 10 })).toBe(SITE.maxSetback);
});

test("entrance is the door nearest a plot edge; none without doors", () => {
  const plot = plotOf(foot);
  const e = pickEntrance([{ x: 6, z: -4 }, { x: 12, z: -2 }], plot);
  expect(e).toMatchObject({ x: 12, z: -2, side: "x1" }); // 4 m from the east edge
  expect(pickEntrance([], plot)).toBeNull();
  const l = layoutOf(foot, []);
  expect(l.path).toBeNull();
  expect(l.walls).toHaveLength(4); // closed wall, no gate
});

test("path runs from the door to the plot edge", () => {
  const l = layoutOf(foot, [{ x: 12, z: -2 }]);
  expect(l.path).toEqual({ x0: 12, x1: 16, z0: -2 - SITE.pathWidth / 2, z1: -2 + SITE.pathWidth / 2 });
});

test("boundary leaves a gate gap at the path and stays on the plot edge", () => {
  const plot = plotOf(foot);
  const e = pickEntrance([{ x: 12, z: -2 }], plot)!;
  const walls = boundaryOf(plot, e);
  expect(walls).toHaveLength(5);
  const gate = SITE.gateWidth;
  const east = walls.filter((w) => Math.abs((w.x0 + w.x1) / 2 - plot.x1) < 1e-9);
  expect(east).toHaveLength(2);
  const gap = Math.max(...east.map((w) => w.z0)) - Math.min(...east.map((w) => w.z1));
  expect(gap).toBeCloseTo(gate);
  expect(walls.some((w) => inRect(w, 16, -2))).toBe(false); // the path point is open
});

test("planting stays in the plot, off the footprint and off the path", () => {
  for (const doors of [[{ x: 12, z: -2 }], [{ x: 6, z: 0 }], [{ x: 0, z: -4 }], []]) {
    const l = layoutOf(foot, doors);
    expect(l.plants.length).toBeGreaterThan(3);
    for (const p of l.plants) {
      expect(inRect(l.plot, p.x, p.z)).toBe(true);
      expect(inRect({ x0: foot.x0 - 1, z0: foot.z0 - 1, x1: foot.x1 + 1, z1: foot.z1 + 1 }, p.x, p.z)).toBe(false);
      if (l.path) expect(inRect(l.path, p.x, p.z)).toBe(false);
    }
  }
  expect(layoutOf(foot, [{ x: 12, z: -2 }])).toEqual(layoutOf(foot, [{ x: 12, z: -2 }])); // deterministic
});

const DOORS = [[{ x: 12, z: -2 }], [{ x: 6, z: 0 }], [{ x: 0, z: -4 }], [{ x: 6, z: -8 }], []];
const FEET: Rect[] = [foot, { x0: 3, z0: 2, x1: 9.5, z1: 14 }, { x0: -20, z0: -30, x1: 40, z1: 10 }];
const overlaps = (a: Rect, b: Rect) => a.x0 < b.x1 && a.x1 > b.x0 && a.z0 < b.z1 && a.z1 > b.z0;
const around = (x: number, z: number, r: number): Rect => ({ x0: x - r, x1: x + r, z0: z - r, z1: z + r });

test("the layout is a pure function of the footprint and doors (same seed, same plot), and the seed follows the footprint", () => {
  for (const f of FEET) for (const d of DOORS) expect(layoutOf(f, d)).toEqual(layoutOf({ ...f }, d.map((x) => ({ ...x }))));
  expect(seedOf(foot)).not.toBe(seedOf({ ...foot, x1: 12.5 }));
  const species = new Set(layoutOf(foot, DOORS[0]).plants.filter((p) => p.kind === "tree").map((p) => p.species));
  expect(species.size).toBe(3); // the three tree variants all show on a four-tree plot
});

test("props stay in the plot, off the house, the path and the gate, and never overlap each other or the planting", () => {
  for (const f of FEET) for (const doors of DOORS) {
    const l = layoutOf(f, doors);
    expect(l.props.length).toBeGreaterThan(0);
    for (const [i, p] of l.props.entries()) {
      expect(inRect(l.plot, p.x, p.z)).toBe(true);
      expect(overlaps(around(p.x, p.z, p.r * 0.9), f)).toBe(false);
      if (l.path) expect(overlaps(around(p.x, p.z, p.r * 0.9), l.path)).toBe(false);
      if (l.gate) expect(overlaps(around(p.x, p.z, p.r), l.gate)).toBe(false);
      for (const q of l.props.slice(i + 1)) expect(Math.hypot(p.x - q.x, p.z - q.z)).toBeGreaterThanOrEqual(p.r + q.r - 1e-9 - (p.kind === "chair" || q.kind === "chair" ? 0.1 : 0));
      for (const q of l.plants) expect(Math.hypot(p.x - q.x, p.z - q.z)).toBeGreaterThan(p.r);
    }
    for (const b of l.beds) {
      expect(overlaps(b.rect, f)).toBe(false);
      if (l.path) expect(overlaps(b.rect, l.path)).toBe(false);
      for (const fl of b.flowers) expect(inRect(b.rect, fl.x, fl.z)).toBe(true);
    }
    for (const h of l.hedge) {
      expect(inRect(l.plot, h.x, h.z)).toBe(true);
      if (l.gate) expect(Math.hypot(h.x - (l.gate.x0 + l.gate.x1) / 2, h.z - (l.gate.z0 + l.gate.z1) / 2)).toBeGreaterThan(SITE.gateWidth / 2);
    }
  }
});

test("a door on the house face gets planters, lamps beside the path and flower beds; the villa plot has a patio set and a bench", () => {
  const l = layoutOf(foot, DOORS[0]);
  const kinds = l.props.map((p) => p.kind);
  expect(kinds.filter((k) => k === "planter")).toHaveLength(2);
  expect(kinds.filter((k) => k === "lamp")).toHaveLength(2);
  expect(kinds).toContain("table");
  expect(kinds.filter((k) => k === "chair")).toHaveLength(4);
  expect(l.beds).toHaveLength(2);
});

test("pilasters stand at the corners, every few metres and beside the gate; the gate leaf fills the gap", () => {
  const l = layoutOf(foot, DOORS[0]);
  const corners = [[-4, -12], [16, -12], [-4, 4], [16, 4]];
  for (const [x, z] of corners) expect(l.pilasters.some((p) => Math.hypot(p.x - x, p.z - z) < 0.3)).toBe(true);
  expect(l.pilasters.filter((p) => p.gate)).toHaveLength(2);
  const posts = l.pilasters.filter((p) => p.gate);
  expect(Math.abs(posts[0].z - posts[1].z)).toBeGreaterThan(SITE.gateWidth); // outside the gap
  expect(l.gate).toEqual({ x0: 16 - 0.04, x1: 16 + 0.04, z0: -2 - SITE.gateWidth / 2, z1: -2 + SITE.gateWidth / 2 });
  // no gap along the west edge longer than the spacing
  const west = l.pilasters.filter((p) => Math.abs(p.x + 4) < 0.01).map((p) => p.z).sort((a, b) => a - b);
  west.slice(1).forEach((z, i) => expect(z - west[i]).toBeLessThanOrEqual(SITE.pilasterEvery + 1e-9));
  expect(layoutOf(foot, []).gate).toBeNull();
});

test("colliders: every tree trunk and every prop is a circle, inside the plot", () => {
  for (const doors of DOORS) {
    const l = layoutOf(foot, doors);
    const c = circlesOf(l);
    expect(c).toHaveLength(l.plants.filter((p) => p.kind === "tree").length + l.props.length);
    for (const k of c) expect(inRect(l.plot, k.x, k.z)).toBe(true);
  }
});
