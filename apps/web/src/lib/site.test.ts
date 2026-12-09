import { expect, test } from "vitest";
import { boundaryOf, layoutOf, pickEntrance, plotOf, setbackFor, SITE, type Rect } from "./site";

const foot: Rect = { x0: 0, z0: -8, x1: 12, z1: 0 };
const inRect = (r: Rect, x: number, z: number) => x >= r.x0 && x <= r.x1 && z >= r.z0 && z <= r.z1;

test("plot is the footprint plus a clamped setback", () => {
  const p = plotOf(foot);
  expect(setbackFor(foot)).toBe(3);
  expect(p).toEqual({ x0: -3, z0: -11, x1: 15, z1: 3 });
  expect(setbackFor({ x0: 0, z0: 0, x1: 100, z1: 10 })).toBe(SITE.maxSetback);
});

test("entrance is the door nearest a plot edge; none without doors", () => {
  const plot = plotOf(foot);
  const e = pickEntrance([{ x: 6, z: -4 }, { x: 12, z: -2 }], plot);
  expect(e).toMatchObject({ x: 12, z: -2, side: "x1" }); // 3 m from the east edge
  expect(pickEntrance([], plot)).toBeNull();
  const l = layoutOf(foot, []);
  expect(l.path).toBeNull();
  expect(l.walls).toHaveLength(4); // closed wall, no gate
});

test("path runs from the door to the plot edge", () => {
  const l = layoutOf(foot, [{ x: 12, z: -2 }]);
  expect(l.path).toEqual({ x0: 12, x1: 15, z0: -2 - SITE.pathWidth / 2, z1: -2 + SITE.pathWidth / 2 });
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
  expect(walls.some((w) => inRect(w, 15, -2))).toBe(false); // the path point is open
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
