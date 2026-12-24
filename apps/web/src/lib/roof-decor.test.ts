import * as THREE from "three";
import { expect, test } from "vitest";
import { inside, type Pt } from "./furnish";
import { roofs, setRoofVisible } from "./roof";
import { buildRoofDecor, type DecorFloor, type DecorRoof, type Level, pipesOf, tankOf } from "./roof-decor";

const box = (x: number, y: number, w: number, d: number): Pt[] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];
const W = 10000, D = 8000;
const roof = (kind: string, extra: Partial<DecorRoof> = {}): DecorRoof => ({ kind, polygon: box(0, 0, W, D), base_elevation: { value: 3000 }, ...(kind === "flat" ? { thickness: { value: 150 } } : { overhang: { value: 500 }, pitch: { value: 30 }, edge_thickness: { value: 150 } }), ...extra });
const floor = (extra: Partial<DecorFloor> = {}, w = W, d = D): DecorFloor => {
  const c = box(100, 100, w - 200, d - 200);
  return { elevation: { value: 0 }, rooms: [{ polygon: box(200, 200, w - 400, d - 400) }], openings: [], walls: c.map((a, i) => ({ centreline: { start: a, end: c[(i + 1) % 4] }, thickness: { value: 200 } })), ...extra };
};
const at = (f: DecorFloor, elevation = 0, id = String(elevation)): Level => ({ id, floor: f, offset: { x: 0, y: 0 }, elevation });
const pipes = (...l: Level[]) => [...pipesOf(l).values()];

test("a gable's pipes stand under its eaves, on the outside of the walls, never on the gable ends", () => {
  const [p] = pipes(at(floor({ roofs: [roof("gable", { ridge_axis: "x" })] })));
  expect(p).toHaveLength(2);
  p.forEach((q) => {
    expect(Math.abs(q.out[1])).toBe(1);
    expect(inside(q.at, box(0, 0, W, D))).toBe(false);
    expect(q.z1).toBeLessThan(3000 - 500 * Math.tan(Math.PI / 6));
    expect([q.z0, q.shoe]).toEqual([0, true]);
  });
  const [shed] = pipes(at(floor({ roofs: [roof("shed", { rise_deg: 90 })] })));
  expect(shed.map((q) => q.out[1])).toEqual([-1, -1]); // the low side only
});

test("a pipe keeps clear of openings and balconies, and is left out where nothing is free", () => {
  const wide = (y: number) => ({ span: { start: [100, y] as Pt, end: [W - 100, y] as Pt } });
  const gable = roof("gable", { ridge_axis: "x" });
  expect(pipes(at(floor({ roofs: [gable], openings: [wide(100)] })))[0].every((q) => q.out[1] === 1)).toBe(true);
  expect(pipes(at(floor({ roofs: [gable], openings: [wide(100), wide(D - 100)] })))[0]).toEqual([]);
  const porch = { polygon: box(0, -2000, W, 2000) };
  expect(pipes(at(floor({ roofs: [gable], balconies: [porch] })))[0].every((q) => q.out[1] === 1)).toBe(true);
});

test("a pipe runs on down the floors below, and stops on the roof of a wider one", () => {
  const top = floor({ roofs: [roof("hip")], elevation: { value: 0 } });
  const [low, high] = pipes(at(floor()), at(top, 3200));
  expect(low.map((q) => [q.z0, q.z1, q.shoe, q.inlet])).toEqual(high.map(() => [0, 3200, true, null]));
  expect(high.every((q) => !q.shoe)).toBe(true);
  const wider = pipes(at(floor({}, W + 6000, D + 6000)), at(top, 3200));
  expect(wider[1].filter((q) => q.at[0] > 0 && q.at[1] > 0).every((q) => q.shoe)).toBe(true);
  expect(wider[0].every((q) => q.at[0] < 0 || q.at[1] < 0)).toBe(true);
});

test("the water tank stands on the flat roof of an Indian or Gulf house, on its stair room first", () => {
  const flat = (house_style: string, extra = {}) => [at(floor({ house_style, roofs: [roof("flat", extra)] }))];
  expect(tankOf(flat("european"))).toBeNull();
  const deck = tankOf(flat("indian"))!.tank;
  expect([deck.z, inside(deck.at, box(900, 900, W - 1800, D - 1800))]).toEqual([3150, true]);
  const cabin = { polygon: box(4000, 3000, 2600, 3200), height: { value: 2400 }, roof_thickness: { value: 120 } };
  const up = tankOf(flat("gulf", { cabin }))!.tank;
  expect([up.at, up.z]).toEqual([[5300, 4600], 5670]);
  expect(tankOf([at(floor({ house_style: "indian", roofs: [roof("flat", { polygon: box(0, 0, 1500, 1500) })] }))])).toBeNull();
});

test("it is decor that comes and goes with the roof", () => {
  const root = new THREE.Group();
  const g = buildRoofDecor([at(floor({ house_style: "indian", roofs: [roof("flat")] }), 0, "a")], "a", "#fff")!;
  root.add(g);
  expect(roofs(root)).toHaveLength(4); // pipes, tank, its lid and outlet, its stand
  setRoofVisible(root, false);
  g.children.forEach((m) => expect([m.visible, m.userData.decor]).toEqual([false, true]));
  const b = new THREE.Box3().setFromObject(g);
  expect(b.min.y).toBeGreaterThanOrEqual(0);
  expect(b.max.y).toBeGreaterThan(4.5);
  expect(buildRoofDecor([at(floor(), 0, "a")], "a", "#fff")).toBeNull();
});
