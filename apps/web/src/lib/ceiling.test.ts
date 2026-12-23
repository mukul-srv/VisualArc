import * as THREE from "three";
import { expect, test } from "vitest";
import { buildCeiling, ceilingPlan, type CeilingFloor, CORNICE, FAN, LAMP_DROP, lampAt, TRAY } from "./ceiling";
import { inside, type Pt } from "./furnish";
import { CEILING_LAYER } from "./walk";

const box = (x: number, y: number, w: number, d: number): Pt[] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];
const floor = (name: string, w = 5000, d = 4000, extra: Partial<CeilingFloor> = {}): CeilingFloor => ({
  rooms: [{ id: "r1", name, polygon: box(0, 0, w, d) } as CeilingFloor["rooms"][number]],
  openings: [], ceiling_height: { value: 3000 }, ceilings: [{ polygon: box(-200, -200, w + 400, d + 400) }], ...extra,
});
const in_ = (house_style: string, f: CeilingFloor): CeilingFloor => ({ ...f, house_style });
const L = (r: { a: Pt; b: Pt }) => Math.hypot(r.a[0] - r.b[0], r.a[1] - r.b[1]);
const total = (f: CeilingFloor) => ceilingPlan(in_("european", f), [])[0].cornice.reduce((s, r) => s + L(r), 0);

test("the cornice runs round the room, meets in mitres and stops at openings that reach the ceiling", () => {
  const [r] = ceilingPlan(in_("european", floor("Bedroom")), []);
  expect(r.cornice).toHaveLength(4);
  r.cornice.forEach((c, i) => expect(c.b1).toEqual(r.cornice[(i + 1) % 4].a1));
  expect(r.cornice[0].a1).toEqual([CORNICE.out, CORNICE.out]);
  const gap = (height: number) => total(floor("Bedroom", 5000, 4000, { openings: [{ wall_id: "w", kind: "passage", span: { start: [1000, -100], end: [2000, -100] }, height: { value: height }, sill_height: { value: 0 } }] }));
  expect(gap(2100)).toBe(18000);
  expect(gap(3000)).toBe(17000);
});

test("nothing hangs where there is no ceiling: courtyards, stairwells, floors without one", () => {
  expect(ceilingPlan(in_("indian", floor("Living", 5000, 4000, { ceilings: [] })), [])).toEqual([]);
  const away = ceilingPlan(in_("indian", floor("Hall", 5000, 4000, { ceilings: [{ polygon: box(9000, 0, 100, 100) }] })), [])[0];
  expect([away.cornice, away.lights, away.fans, away.tray]).toEqual([[], [], [], null]);
  const hole = box(0, 0, 2000, 4000);
  const stair = ceilingPlan(in_("indian", floor("Living", 6000, 4000, { ceilings: [{ polygon: box(0, 0, 6000, 4000), holes: [hole] }] })), [])[0];
  expect(stair.tray).toBeNull();
  expect(stair.lights.length).toBeGreaterThan(0);
  expect([...stair.lights, ...stair.fans].some((p) => inside(p, hole))).toBe(false);
});

test("walls lower than the ceiling get nothing", () => {
  const walls = [{ id: "w", centreline: { start: [0, -100] as Pt, end: [5000, -100] as Pt }, thickness: { value: 200 }, height: { value: 2400 } }];
  expect(ceilingPlan(in_("indian", floor("Living", 5000, 4000, { walls })), [])).toEqual([]);
});

test("the house style decides: border and fan in Indian living rooms, plain cornice in European ones", () => {
  const [ind] = ceilingPlan(in_("indian", floor("Living")), []);
  expect(ind.cornice).toEqual([]);
  expect(ind.tray!.inner[0]).toEqual([TRAY.width, TRAY.width]);
  expect(ind.fans).toEqual([[2500, 2000]]);
  const [eur] = ceilingPlan(in_("european", floor("Living")), []);
  expect([eur.tray, eur.fans]).toEqual([null, []]);
  expect(ceilingPlan(in_("indian", floor("Living", 5000, 1900)), [])[0].tray).toBeNull(); // too narrow for a border
  const low = floor("Bedroom", 5000, 4000, { ceiling_height: { value: 2500 } });
  expect(ceilingPlan(in_("indian", low), [])[0].fans).toEqual([]); // blades would hang below head height
  const shaped = floor("Living");
  shaped.rooms[0].polygon = [[0, 0], [8000, 0], [8000, 4000], [4000, 4000], [4000, 8000], [0, 8000]];
  shaped.ceilings = [{ polygon: box(-200, -200, 9000, 9000) }];
  const t = ceilingPlan(in_("indian", shaped), [])[0].tray!;
  expect(t.inner[3]).toEqual([3500, 3500]); // it follows the inside corner
});

test("recessed lights are even, clear of walls, pendants and fans, and few", () => {
  const [k] = ceilingPlan(in_("european", floor("Kitchen", 4000, 3000)), [[1000, 750]]);
  expect(k.lights).toHaveLength(3); // 2 x 2, less the one under the pendant
  const [hall] = ceilingPlan(in_("european", floor("Living", 20000, 15000)), []);
  expect(hall.lights.length).toBeLessThanOrEqual(12);
  const [bed] = ceilingPlan(in_("indian", floor("Bedroom")), []);
  for (const p of bed.lights) for (const q of bed.fans) expect(Math.hypot(p[0] - q[0], p[1] - q[1])).toBeGreaterThan(FAN.radius);
  expect(ceilingPlan(in_("indian", floor("Store")), [])[0].lights).toEqual([]);
  expect(ceilingPlan(in_("european", floor("Room 4")), [])[0].lights.length).toBeGreaterThan(0); // an unknown name is lit
});

test("the room lamp hangs under the ceiling inside its own room, also in an L, and nowhere outside", () => {
  const ring: Pt[] = [[0, 0], [9000, 0], [9000, 2000], [2000, 2000], [2000, 9000], [0, 9000]];
  const f = floor("Bedroom", 9000, 9000);
  const g = buildCeiling({ ...f, rooms: [{ ...f.rooms[0], polygon: ring }] }, 3, "#fff", []);
  const at = lampAt(g, 1, -8)!;
  expect(at[1]).toBeCloseTo(3 - LAMP_DROP);
  expect(inside([at[0] * 1000, -at[2] * 1000], ring)).toBe(true);
  expect(lampAt(g, 5, -5)).toBeNull();
});

test("the built ceiling stays between the drop and the ceiling, is drawn only while walking and cannot be picked", () => {
  const g = buildCeiling(in_("indian", floor("Living")), 3.1, "#ffffff", []);
  const bb = new THREE.Box3().setFromObject(g);
  expect(bb.max.y).toBeLessThanOrEqual(3.1 + 1e-6);
  expect(bb.min.y).toBeGreaterThan(3.1 - (FAN.drop + 60) / 1000);
  expect(bb.min.x).toBeGreaterThanOrEqual(-1e-6);
  expect(bb.max.z).toBeLessThanOrEqual(1e-6); // plan y goes to -z
  expect(g.children.length).toBeGreaterThan(2);
  const always = new THREE.Raycaster(new THREE.Vector3(2.5, 0, -2), new THREE.Vector3(0, 1, 0));
  always.layers.enableAll();
  expect(always.intersectObject(g, true)).toEqual([]);
  for (const m of g.children) {
    expect(m.layers.mask).toBe(1 << CEILING_LAYER);
    expect(m.userData).toMatchObject({ decor: true, overhead: true });
  }
});

test("at a short step in the wall the cornice stays joined; beside a side without one it ends square", () => {
  const step = floor("Bedroom");
  step.rooms[0].polygon = [[0, 0], [5000, 0], [5000, 2000], [4920, 2000], [4920, 4000], [0, 4000]]; // an 80 mm jog
  const [r] = ceilingPlan(in_("european", step), []);
  expect(r.cornice).toHaveLength(6);
  r.cornice.forEach((c, i) => expect(c.b1).toEqual(r.cornice[(i + 1) % 6].a1));
  // the first side opens to the ceiling along its whole length: its neighbours are not mitred towards nothing
  const open = floor("Bedroom", 5000, 4000, { openings: [{ wall_id: "w", kind: "passage", span: { start: [0, -100], end: [5000, -100] }, height: { value: 3000 }, sill_height: { value: 0 } }] });
  const [o] = ceilingPlan(in_("european", open), []);
  expect(o.cornice).toHaveLength(3);
  expect(o.cornice[0].a1).toEqual([5000 - CORNICE.out, 0]);
  expect(o.cornice[2].b1).toEqual([CORNICE.out, 0]);
});
