import { describe, expect, it } from "vitest";
import { SIZES, type Kind, type Pt, type RoomIn } from "./furnish";
import { clashes, isClear, placeNear, type Site } from "./furniture-place";

const room: RoomIn = { id: "r", name: "Living", polygon: [[0, 0], [5000, 0], [5000, 4000], [0, 4000]] };
const body = (kind: Kind, x: number, y: number, rot = 0) => ({ kind, x, y, rot, w: SIZES[kind][0], d: SIZES[kind][1], h: SIZES[kind][2] });
const site = (others: Site["others"] = [], openings: Site["openings"] = []): Site => ({ others, blocks: [], openings });

describe("clashes", () => {
  it("is about shared floor and height", () => {
    expect(clashes(body("sofa", 2000, 2000), body("armchair", 2000, 2000))).toBe(true);
    expect(clashes(body("sofa", 2000, 2000), body("rug", 2000, 2000))).toBe(false);
    expect(clashes(body("chair", 2000, 2000), body("dining-table", 2000, 2000))).toBe(false);
    expect(clashes(body("wall-cabinet", 2000, 200), body("counter", 2000, 300))).toBe(false); // hangs above it
    expect(clashes(body("wall-cabinet", 2000, 200), body("fridge", 2000, 300))).toBe(true);
  });
});

describe("placeNear", () => {
  it("moves an added piece off the one already there", () => {
    const there = body("sofa", 2500, 2000);
    const got = placeNear(room, there, site([there]))!;
    expect(isClear(site([there]), { ...there, ...got })).toBe(true);
    expect([got.x, got.y]).not.toEqual([2500, 2000]);
  });
  it("keeps a free spot, and says when there is none", () => {
    expect(placeNear(room, body("sofa", 2500, 2000), site())).toEqual({ x: 2500, y: 2000, rot: 0 });
    const full = { ...body("bed", 2500, 2000), w: 5000, d: 4000 };
    expect(placeNear(room, body("armchair", 2500, 2000), site([full]))).toBeNull();
  });
  it("snaps a wall-hung kind flat to the nearest wall, facing in", () => {
    const got = placeNear(room, body("art", 2000, 700), site())!;
    expect(got.x).toBeCloseTo(2000);
    expect(got.y).toBeCloseTo(SIZES.art[1] / 2 + 5);
    expect(got.rot).toBeCloseTo(Math.PI / 2);
  });
  it("does not hang art across a door", () => {
    const door = { kind: "door", span: { start: [1500, 0] as Pt, end: [2500, 0] as Pt }, width: { value: 1000 } };
    const got = placeNear(room, body("art", 2000, 100), site([], [door]))!;
    expect(got.y > 100 || Math.abs(got.x - 2000) >= 990).toBe(true);
  });
});
