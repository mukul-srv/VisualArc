import { expect, test } from "vitest";
import { applyOps, EMPTY_HISTORY, push, removeWallOp, undo, type EditModel } from "./plan-edit";
import { AUTO_NOTE, acceptPlan, acceptOp, acceptOps, chips, inReview, visibleGhosts, CONFIRMED_NOTE, ghostAt, ghostsIn, type Ghost } from "./suggest";

const g = (x0: number, y0: number, x1: number, y1: number): Ghost => ({ start: [x0, y0], end: [x1, y1], thickness: 120 });
const empty: EditModel = { walls: [], openings: [], rooms: [] };
const room = (name: string): EditModel => ({
  ...empty,
  rooms: [{ id: "r1", polygon: [[0, 0], [4000, 0], [4000, 3000], [0, 3000]], name, name_source: "inferred", area: 12e6, label_point: [2000, 1500] }],
});

test("accepting a ghost is a normal add_wall edit that carries the confirmation note", () => {
  const op = acceptOp("e1", g(0, 0, 4000, 0));
  expect(op).toMatchObject({ op: "add_wall", id: "e1", thickness: 120, note: CONFIRMED_NOTE });
  const w = applyOps(empty, [op]).walls[0];
  expect(w.provenance).toBe("user_provided");
  expect(w.handles).toEqual(["e1"]);
});

test("accept all gives unique ids that continue after the existing edits", () => {
  const ops = acceptOps([g(0, 0, 4000, 0), g(0, 0, 0, 3000), g(4000, 0, 4000, 3000)], [{ op: "rename_room", id: "e4", point: [0, 0], name: "x" }]);
  expect(ops.map((o) => o.id)).toEqual(["e5", "e6", "e7"]);
});

test("after accept all a wrong wall is dropped, and undo brings it back", () => {
  const ops = acceptOps([g(0, 0, 4000, 0), g(0, 0, 0, 3000)], []);
  let h = ops.reduce(push, EMPTY_HISTORY);
  const all = applyOps(empty, h.done);
  expect(all.walls).toHaveLength(2);
  h = push(h, removeWallOp("e3", all.walls[1])); // the user taps the second wall
  expect(applyOps(empty, h.done).walls).toHaveLength(1);
  expect(applyOps(empty, undo(h).done).walls).toHaveLength(2);
});

test("a tap finds the ghost under it; a miss finds none", () => {
  const ghosts = [g(0, 0, 4000, 0), g(0, 0, 0, 3000)];
  expect(ghostAt(ghosts, [2000, 30], 20)).toBe(ghosts[0]);
  expect(ghostAt(ghosts, [20, 1500], 20)).toBe(ghosts[1]);
  expect(ghostAt(ghosts, [2000, 500], 20)).toBeNull();
});

test("box select takes only the ghosts wholly inside", () => {
  const ghosts = [g(0, 0, 4000, 0), g(0, 0, 0, 3000), g(5000, 0, 9000, 0)];
  expect(ghostsIn(ghosts, [-100, 3500], [4100, -100])).toEqual([ghosts[0], ghosts[1]]);
});

test("name chips appear only inside a room that does not carry the name yet", () => {
  const labels = [{ text: "Kitchen", at: [2000, 1000] as [number, number] }, { text: "Hall", at: [9000, 9000] as [number, number] }];
  expect(chips(labels, empty)).toEqual([]); // no rooms yet: nothing to name
  expect(chips(labels, room("Room 1"))).toEqual([{ text: "Kitchen", at: [2000, 1000], point: [2000, 1500] }]);
  expect(chips(labels, room("kitchen"))).toEqual([]);
});

test("a dropped wall can be dropped again after undo: its id stays in the review list", () => {
  const ops = acceptOps([g(0, 0, 4000, 0)], []);
  let h = ops.reduce(push, EMPTY_HISTORY);
  const review = ops.map((o) => o.id);
  const wall = applyOps(empty, h.done).walls[0];
  expect(inReview(review, wall)).toBe(true);
  h = push(h, removeWallOp("e2", wall)); // dropped
  h = undo(h); // brought back
  const back = applyOps(empty, h.done).walls[0];
  expect(inReview(review, back)).toBe(true);
  expect(inReview([], back)).toBe(false);
});

test("the single-lines toggle shows or hides one-line suggestions without touching the others", () => {
  const found: Ghost[] = [{ ...g(0, 0, 4000, 0), kind: "double" }, { ...g(0, 0, 0, 3000), kind: "single" }, g(4000, 0, 4000, 3000)];
  expect(visibleGhosts(found, false)).toEqual([found[0], found[2]]);
  expect(visibleGhosts(found, true)).toEqual(found);
});

test("an automatic read builds every suggestion with the automatic-read note, and stops at the edit limit", () => {
  const list = [g(0, 0, 4000, 0), g(0, 0, 0, 3000)];
  const p = acceptPlan(list, list, [], 0, 10, AUTO_NOTE);
  expect(p.ok && p.ops.map((o) => o.op === "add_wall" && o.note)).toEqual([AUTO_NOTE, AUTO_NOTE]);
  expect(acceptPlan(list, list, [], 9, 10, AUTO_NOTE).ok).toBe(false);
});
