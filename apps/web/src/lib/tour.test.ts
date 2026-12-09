import { readdirSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { inside, type Pt } from "./furnish";
import { gridOf, nearest, passable, planTour, sight, TIGHT, type TourFloor } from "./tour";

const dir = new URL("../../../../fixtures/expected/", import.meta.url);
const fixtures = readdirSync(dir)
  .filter((f) => f.endsWith(".canonical.json"))
  .map((f) => [f, JSON.parse(readFileSync(new URL(f, dir), "utf8")).buildings[0].floors[0] as TourFloor] as const);

const inRoom = (f: TourFloor, p: Pt) => f.rooms.some((r) => inside(p, r.polygon) && !(r.holes ?? []).some((h) => inside(p, h)));
/** Within the opening's width, and no deeper than its wall. */
function inAperture(f: TourFloor, id: string, p: Pt) {
  const o = f.openings.find((x) => x.id === id)!;
  const [s, e] = [o.span.start, o.span.end];
  const len = Math.hypot(e[0] - s[0], e[1] - s[1]);
  const [ux, uy] = [(e[0] - s[0]) / len, (e[1] - s[1]) / len];
  const along = (p[0] - s[0]) * ux + (p[1] - s[1]) * uy;
  const off = Math.abs((p[1] - s[1]) * ux - (p[0] - s[0]) * uy);
  return along >= 0 && along <= len && off <= f.walls!.find((w) => w.id === o.wall_id)!.thickness.value / 2 + 1;
}
/** Every step of the tour stays in a room, or leaves it only inside the aperture of the opening it names. */
function check(f: TourFloor) {
  const tour = planTour(f);
  tour.points.slice(0, -1).forEach((a, i) => {
    const b = tour.points[i + 1];
    const n = Math.ceil(Math.hypot(b.at[0] - a.at[0], b.at[1] - a.at[1]) / 10) || 1;
    for (let k = 0; k <= n; k++) {
      const p: Pt = [a.at[0] + ((b.at[0] - a.at[0]) * k) / n, a.at[1] + ((b.at[1] - a.at[1]) * k) / n];
      const ok = inRoom(f, p) || (!!a.door && inAperture(f, a.door, p));
      expect(ok, `step ${i} at ${p}`).toBe(true);
    }
  });
  expect([...tour.stops.map((s) => s.room), ...tour.unreachable.map((u) => u.id)].sort()).toEqual(f.rooms.map((r) => r.id).sort());
  for (const s of tour.stops) expect(inside(tour.points[s.index].at, f.rooms.find((r) => r.id === s.room)!.polygon)).toBe(true);
  return tour;
}

const rect = (x0: number, y0: number, x1: number, y1: number): Pt[] => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const m = (value: number) => ({ value });
const door = (id: string, start: Pt, end: Pt, sill = 0, height = 2100) => ({ id, wall_id: "w", span: { start, end }, sill_height: m(sill), height: m(height) });
const walls = [{ id: "w", thickness: m(200) }];
// an L-shaped room (its middle is outside it), a room behind a wall at x = 6000..6200, and one with no way in
const L: Pt[] = [[0, 0], [6000, 0], [6000, 1500], [1500, 1500], [1500, 6000], [0, 6000]];
const plan = (opening: TourFloor["openings"][number]): TourFloor => ({
  rooms: [
    { id: "l", name: "L", polygon: L },
    { id: "b", name: "B", polygon: rect(6200, 0, 9000, 3000) },
    { id: "c", name: "C", polygon: rect(3000, 3000, 5000, 5000) },
  ],
  openings: [opening],
  walls,
});

describe("planTour", () => {
  it.each(fixtures)("keeps to rooms and openings on %s", (_, floor) => {
    check(floor);
  });

  it("joins fixture rooms through their doors only", () => {
    const floor = fixtures.find(([f]) => f.startsWith("fixture_openings"))![1];
    const tour = check(floor);
    const doors = new Set(floor.openings.filter(passable).map((o) => o.id));
    expect(tour.stops.length).toBeGreaterThan(1);
    expect(tour.points.flatMap((p) => p.door ?? []).every((d) => doors.has(d))).toBe(true);
    // with every opening gone, only the starting room is left
    expect(check({ ...floor, openings: [] }).stops).toHaveLength(1);
  });

  it("walks round an L-shaped room, through a door, and lists the room with no way in", () => {
    const tour = check(plan(door("d", [6100, 300], [6100, 1200])));
    expect(tour.stops.map((s) => s.room)).toEqual(["l", "b"]);
    expect(tour.unreachable).toEqual([{ id: "c", name: "C" }]);
    const crossing = tour.points.findIndex((p) => p.door === "d");
    expect(tour.points[crossing].at[1]).toBe(750);
    expect(tour.points[crossing + 1].at[1]).toBe(750);
  });

  it("passes a floor-level tall opening, not a window with a sill, a low or a narrow one", () => {
    const span = (o: TourFloor["openings"][number]) => check(plan(o)).stops.length;
    expect(span(door("d", [6100, 300], [6100, 1200], 0, 2400))).toBe(2);
    expect(span(door("d", [6100, 300], [6100, 1200], 900, 1200))).toBe(1);
    expect(span(door("d", [6100, 300], [6100, 1200], 0, 1500))).toBe(1);
    expect(span(door("d", [6100, 300], [6100, 700]))).toBe(1);
  });

  it("reaches a door whose nearest free cell is far down a narrow neck", () => {
    // 330 mm wide and between two rows of grid cells: the first usable cell is over 500 mm from the door
    const neck: Pt[] = [[0, 0], [3000, 0], [3000, 1020], [3500, 1020], [3500, 1350], [3000, 1350], [3000, 3000], [0, 3000]];
    const f: TourFloor = {
      rooms: [{ id: "a", name: "A", polygon: neck }, { id: "b", name: "B", polygon: rect(3700, 0, 5700, 3000) }],
      openings: [door("d", [3600, 935], [3600, 1435])],
      walls,
    };
    expect(check(f).unreachable).toEqual([]);
  });

  it("goes back through a door to reach the next one", () => {
    const f: TourFloor = {
      rooms: [
        { id: "hall", name: "Hall", polygon: rect(0, 0, 6000, 3000), holes: [rect(2800, 1000, 3200, 2000)] },
        { id: "w", name: "W", polygon: rect(-2200, 0, -200, 3000) },
        { id: "e", name: "E", polygon: rect(6200, 0, 8200, 3000) },
      ],
      openings: [door("dw", [-100, 1000], [-100, 1900]), door("de", [6100, 1000], [6100, 1900])],
      walls,
    };
    const tour = check(f);
    expect(tour.stops.map((s) => s.room)).toEqual(["hall", "w", "e"]);
    expect(tour.points.flatMap((p) => p.door ?? [])).toEqual(["dw", "dw", "de"]);
  });
});

describe("planTour on a huge floor", () => {
  it("plans a 200 m x 200 m floor of 4 rooms quickly", () => {
    const h = 100000;
    const floor: TourFloor = {
      rooms: [rect(0, 0, h - 100, h - 100), rect(h + 100, 0, 2 * h, h - 100), rect(0, h + 100, h - 100, 2 * h), rect(h + 100, h + 100, 2 * h, 2 * h)].map((polygon, i) => ({ id: `r${i}`, name: `R${i}`, polygon })),
      openings: [],
      walls,
    };
    const t = performance.now();
    const tour = planTour(floor);
    const ms = performance.now() - t;
    expect(tour.stops.length + tour.unreachable.length).toBe(4);
    expect(ms).toBeLessThan(5000); // generous: guards against a sort per call blowing up, not a tight budget
  });
});

describe("nearest", () => {
  it("picks the same cell as the old stable sort when distances tie behind a wall", () => {
    const poly = rect(0, 0, 6000, 3000);
    const g = gridOf({ poly, rings: [rect(2900, 0, 3100, 2000)] }); // a wall with a gap above it
    const p: Pt = [2500, g.y0 + (Math.floor(1500 / g.cell) + 0.5) * g.cell]; // on a cell-centre row: cells above and below tie
    const ok = (i: number) => g.clear[i] >= 0 && g.x0 + ((i % g.nx) + 0.5) * g.cell > 3100;
    const centre = (i: number): Pt => [g.x0 + ((i % g.nx) + 0.5) * g.cell, g.y0 + (Math.floor(i / g.nx) + 0.5) * g.cell];
    // the old implementation: sort every ok cell by distance (stable), take the first in sight
    const sorted: [number, number][] = [];
    for (let i = 0; i < g.clear.length; i++) if (ok(i)) sorted.push([Math.hypot(centre(i)[0] - p[0], centre(i)[1] - p[1]), i]);
    sorted.sort((a, b) => a[0] - b[0]);
    const first = sorted[0][1];
    const got = nearest(g, p, ok);
    expect(got).toBeGreaterThanOrEqual(0);
    expect(got).not.toBe(first); // the closest cell is behind the wall, so the fallback ran
    const oracle = sorted.find(([, i]) => sight(g, p, centre(i), TIGHT))?.[1];
    expect(got).toBe(oracle);
  });

  it("finds the same cell as a full scan from points inside, on an edge and outside the grid", () => {
    const g = gridOf({ poly: rect(0, 0, 9000, 6000), rings: [rect(2000, 1000, 2600, 5000)] });
    const ok = (i: number) => g.clear[i] >= TIGHT && i % 7 !== 0; // sparse, so some searches run several rings out
    const centre = (i: number): Pt => [g.x0 + ((i % g.nx) + 0.5) * g.cell, g.y0 + (Math.floor(i / g.nx) + 0.5) * g.cell];
    const points: Pt[] = [[1000, 3000], [2300, 3000], [0, 0], [9000, 6000], [-500, 3000], [4500, 7000], [8990, 10]];
    for (const p of points) {
      const sorted: [number, number][] = [];
      for (let i = 0; i < g.clear.length; i++) if (ok(i)) sorted.push([Math.hypot(centre(i)[0] - p[0], centre(i)[1] - p[1]), i]);
      sorted.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
      expect(nearest(g, p, ok)).toBe(sorted.find(([, i]) => sight(g, p, centre(i), TIGHT))?.[1] ?? -1);
    }
  });
});
