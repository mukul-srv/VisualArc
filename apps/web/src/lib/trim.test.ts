import * as THREE from "three";
import { expect, test } from "vitest";
import { applyCutaway, cutPlane } from "./cutaway";
import type { Pt } from "./furnish";
import { buildTrim, TRIM, trimBoards, type Board, type TrimFloor } from "./trim";
import { modelBox } from "./walk";

const T = 200;
// a 4 x 3 m room; its south wall centreline runs half a thickness below the face
const SQUARE: Pt[] = [[0, 0], [4000, 0], [4000, 3000], [0, 3000]];
const SOUTH = { id: "s", centreline: { start: [-100, -100] as Pt, end: [4100, -100] as Pt }, thickness: { value: T }, height: { value: 2700 } };
const opening = (x0: number, x1: number, sill = 0, height = 2100, kind = "door") => ({
  wall_id: "s", kind, span: { start: [x0, -100] as Pt, end: [x1, -100] as Pt }, height: { value: height }, sill_height: { value: sill },
});
const floor = (openings: TrimFloor["openings"], polygon = SQUARE, holes: Pt[][] = []): TrimFloor => ({
  rooms: [{ id: "r", name: "Hall", polygon, holes }], walls: [SOUTH], openings,
});
const skirting = (bs: Board[]) => bs.filter((b) => b.depth === TRIM.skirtD);
const casings = (bs: Board[]) => bs.filter((b) => b.depth !== TRIM.skirtD);
const total = (bs: Board[]) => bs.reduce((s, b) => s + b.len, 0);
/** Skirting along the south face, as [from, to] in x. */
const south = (bs: Board[]) => skirting(bs).filter((b) => Math.abs(b.y - TRIM.skirtD / 2) < 1e-6)
  .map((b) => [Math.round(b.x - b.len / 2), Math.round(b.x + b.len / 2)]).sort((a, b) => a[0] - b[0]);

test("skirting runs inside the room for either winding, and outside a hole", () => {
  const hole: Pt[] = [[1000, 1000], [1500, 1000], [1500, 1500], [1000, 1500]];
  for (const [poly, h] of [[SQUARE, hole], [[...SQUARE].reverse(), [...hole].reverse()]]) {
    const { boards } = trimBoards(floor([], poly, [h]));
    expect(total(boards)).toBeCloseTo(14000 + 2000);
    for (const b of boards) {
      const inRoom = b.x > 0 && b.x < 4000 && b.y > 0 && b.y < 3000;
      const inHole = b.x > 1000 && b.x < 1500 && b.y > 1000 && b.y < 1500;
      expect(inRoom && !inHole).toBe(true);
    }
  }
});

test("a door cuts the skirting to the casing's edge; a window above it does not", () => {
  expect(south(trimBoards(floor([opening(1000, 1900)])).boards)).toEqual([[0, 930], [1970, 4000]]);
  expect(south(trimBoards(floor([opening(1000, 1900, 900, 1200, "window")])).boards)).toEqual([[0, 4000]]);
  expect(south(trimBoards(floor([opening(1000, 1900, 0, 2100, "window")])).boards)).toEqual([[0, 930], [1970, 4000]]); // zero sill
});

test("casings stand on both faces outside the aperture; a window also gets a sill board", () => {
  const door = casings(trimBoards(floor([opening(1000, 1900)])).boards);
  expect(door).toHaveLength(6); // two jambs and a head, twice
  expect([...new Set(door.map((b) => b.y))].sort((a, b) => a - b)).toEqual([-207.5, 7.5]); // half the wall + half the board
  for (const b of door) expect(b.x + b.len / 2 <= 1000 + 1e-6 || b.x - b.len / 2 >= 1900 - 1e-6 || b.z0 >= 2100).toBe(true);
  const win = casings(trimBoards(floor([opening(1000, 1900, 900, 1200, "window")])).boards);
  expect(win).toHaveLength(8);
  expect(win.filter((b) => b.depth === TRIM.sillD).map((b) => [b.z0, b.z1])).toEqual([[870, 900], [870, 900]]);
});

test("an opening at or over a wall end stays within the edge and the wall", () => {
  const at = trimBoards(floor([opening(-100, 800)]));
  expect(south(at.boards)).toEqual([[870, 4000]]);
  for (const b of casings(at.boards)) {
    expect(b.x - b.len / 2).toBeGreaterThanOrEqual(-100 - 1e-6);
    expect(b.len).toBeGreaterThan(0);
  }
  expect(south(trimBoards(floor([opening(3500, 4400)])).boards)).toEqual([[0, 3430]]);
});

test("overlapping openings cut once and no casing crosses the other's aperture", () => {
  const { boards } = trimBoards(floor([opening(1000, 1900), opening(1600, 2500)]));
  expect(south(boards)).toEqual([[0, 930], [2570, 4000]]);
  for (const b of casings(boards)) {
    const over = (x0: number, x1: number) => b.x - b.len / 2 < x1 - 1e-6 && b.x + b.len / 2 > x0 + 1e-6 && b.z0 < 2100;
    expect(over(1000, 1900) || over(1600, 2500)).toBe(false);
  }
});

test("an opening to the full wall height has no head above the wall", () => {
  const c = casings(trimBoards(floor([opening(1000, 1900, 0, 2700)])).boards);
  expect(c).toHaveLength(4); // jambs only
  expect(Math.max(...c.map((b) => b.z1))).toBe(2700);
});

test("diagonal walls: skirting and casings turn with the wall", () => {
  const rot = ([x, y]: Pt): Pt => [(x - y) * Math.SQRT1_2, (x + y) * Math.SQRT1_2];
  const move = (o: TrimFloor["openings"][number]) => ({ ...o, span: { start: rot(o.span.start), end: rot(o.span.end) } });
  const straight = trimBoards(floor([opening(1000, 1900)])).boards;
  const turned = trimBoards({
    ...floor([move(opening(1000, 1900))], SQUARE.map(rot)),
    walls: [{ ...SOUTH, centreline: { start: rot(SOUTH.centreline.start), end: rot(SOUTH.centreline.end) } }],
  }).boards;
  expect(turned).toHaveLength(straight.length);
  turned.forEach((b, i) => {
    const [x, y] = rot([straight[i].x, straight[i].y]);
    expect(b.x).toBeCloseTo(x);
    expect(b.y).toBeCloseTo(y);
    expect(b.len).toBeCloseTo(straight[i].len);
    expect(Math.cos(b.angle - straight[i].angle)).toBeCloseTo(Math.SQRT1_2);
  });
});

test("missing thickness: counted, no casing guessed, and no skirting across the doorway", () => {
  for (const walls of [[{ ...SOUTH, thickness: null }], []]) {
    const r = trimBoards({ ...floor([opening(1000, 1900)]), walls });
    expect(r.skipped).toBe(1);
    expect(casings(r.boards)).toEqual([]);
    expect(south(r.boards)).toEqual([[0, 930], [1970, 4000]]);
  }
});

test("one unpickable mesh per floor, on the floor, clipped by the cutaway and left out of the model box", () => {
  const { group } = buildTrim(floor([opening(1000, 1900)]), 0.2, "#ffffff");
  expect(group.children).toHaveLength(1);
  const mesh = group.children[0] as THREE.Mesh;
  const box = new THREE.Box3().setFromObject(group);
  expect(box.min.y).toBeCloseTo(0.2);
  expect(box.max.y).toBeCloseTo(0.2 + 2.17);
  expect(box.max.z).toBeCloseTo(0.215); // plan y -215 is three +z
  expect(new THREE.Raycaster(new THREE.Vector3(0.5, 0.24, -1), new THREE.Vector3(0, 0, 1)).intersectObject(group, true)).toEqual([]);
  expect(modelBox(group).isEmpty()).toBe(true);
  const plane = cutPlane(1.4);
  applyCutaway(group, plane);
  expect((mesh.material as THREE.Material).clippingPlanes).toEqual([plane]);
  applyCutaway(group, null);
  expect((mesh.material as THREE.Material).clippingPlanes).toBeNull();
});
