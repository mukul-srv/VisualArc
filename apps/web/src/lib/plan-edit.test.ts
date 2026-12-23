import { expect, test } from "vitest";
import type { OverlayData } from "./overlay";
import {
  EDIT, EMPTY_HISTORY, dragOpeningOp, openingDims, addWallOp, applyOps, axisOf, canAdd, dragEndpoint, endpointAt, dragged, hitTest, inspectorRows, isNoop, moveWall, nextId,
  openingFromFields, orthogonal, push, redo, removeOpeningOp, removeWallOp, renameRoomOp, setOpeningOp, setWallOp, slideOpening, snap, snapMove, toEditModel,
  undo, wallFromFields, doorSymbol, flippedSwing, swingOf, type EditModel, type EditWall,
} from "./plan-edit";

// a 8000 x 5000 plan: a bottom wall with a window, a partition and a room each side
const wall = (id: string, start: [number, number], end: [number, number], handles: string[], thickness = 200): EditWall => ({ id, start, end, thickness, handles, provenance: "source_extracted" });
const m: EditModel = {
  walls: [wall("wall-001", [0, 100], [8000, 100], ["A", "B"]), wall("wall-002", [4000, 200], [4000, 4800], ["C", "D"])],
  openings: [{ id: "opening-001", kind: "window", start: [1000, 100], end: [2200, 100], wall_id: "wall-001", width: 1200, height: 1200, sill: 900, provenance: "source_extracted", handles: ["M1"] }],
  rooms: [
    { id: "room-001", polygon: [[200, 200], [3900, 200], [3900, 4800], [200, 4800]], name: "Room 1", name_source: "defaulted", area: 1, label_point: [2000, 2500] },
    { id: "room-002", polygon: [[4100, 200], [7800, 200], [7800, 4800], [4100, 4800]], name: "Room 2", name_source: "defaulted", area: 1, label_point: [6000, 2500] },
  ],
};

test("hit-test: opening before its wall, wall before room, nothing outside", () => {
  expect(hitTest(m, [1500, 100], 10)).toEqual({ kind: "opening", id: "opening-001" });
  expect(hitTest(m, [3000, 100], 10)).toEqual({ kind: "wall", id: "wall-001" });
  expect(hitTest(m, [4000, 3000], 10)).toEqual({ kind: "wall", id: "wall-002" });
  expect(hitTest(m, [2000, 2500], 10)).toEqual({ kind: "room", id: "room-001" });
  expect(hitTest(m, [-500, -500], 10)).toBeNull();
  expect(endpointAt(m.walls[0], [8005, 100], 20)).toBe("end");
  expect(endpointAt(m.walls[0], [4000, 100], 20)).toBeNull();
});

test("snap: 10 mm grid, then other walls' endpoints within 8 px; the dragged wall is skipped", () => {
  expect(snap([1234, 2678], m, 1)).toEqual([1230, 2680]);
  // scale 0.5 px/mm: 8 px = 16 mm; 4008 is within 16 mm of the partition's x = 4000
  expect(snap([4008, 2678], m, 0.5)).toEqual([4000, 2680]);
  expect(snap([4030, 2678], m, 0.5)).toEqual([4030, 2680]);
  expect(snap([4008, 2678], m, 0.5, "wall-002")).toEqual([4010, 2680]);
  expect(EDIT.snapPx).toBe(8);
});

test("orthogonal forces the dominant axis", () => {
  expect(orthogonal([0, 0], [1000, 120])).toEqual([1000, 0]);
  expect(orthogonal([0, 0], [90, -1000])).toEqual([0, -1000]);
});

test("drag handles: body moves, endpoints change length along the axis, openings slide inside the host", () => {
  expect(moveWall(m.walls[1], [100, -50])).toEqual({ start: [4100, 150], end: [4100, 4750] });
  expect(dragEndpoint(m.walls[1], "end", [4300, 3000])).toEqual({ start: [4000, 200], end: [4000, 3000] }); // x ignored: stays vertical
  expect(dragEndpoint(m.walls[1], "end", [4000, 220])).toBeNull(); // shorter than the minimum
  const host = m.walls[0];
  expect(slideOpening(m.openings[0], host, [500, 300])).toEqual({ start: [1500, 100], end: [2700, 100] });
  expect(slideOpening(m.openings[0], host, [-5000, 0])).toEqual({ start: [0, 100], end: [1200, 100] }); // clamped
  expect(slideOpening(m.openings[0], m.walls[1], [100, 0])).toBeNull(); // not its host's direction
});

test("op builders capture the target snapshot and refuse walls with no length", () => {
  const op = setWallOp("e1", m.walls[1], { start: [3000, 200], end: [3000, 4800] })!;
  expect(op).toMatchObject({ op: "set_wall", id: "e1", thickness: 200, target: { start: [4000, 200], end: [4000, 4800], thickness: 200, handles: ["C", "D"] } });
  expect(setWallOp("e1", m.walls[1], { start: [3000, 200], end: [3000, 200] })).toBeNull();
  expect(setWallOp("e1", m.walls[1], { start: [3000, 200], end: [3100, 4800] })).toMatchObject({ op: "set_wall" }); // slanted is fine now
  expect(addWallOp("e2", [0, 0], [1000, 500])).toMatchObject({ op: "add_wall", start: [0, 0], end: [1000, 500] });
  expect(addWallOp("e2", [0, 0], [10, 0])).toBeNull(); // below the minimum length
  expect(addWallOp("e2", [0, 0], [1000, 0])).toMatchObject({ op: "add_wall", thickness: EDIT.defaultThicknessMm });
  expect(removeWallOp("e3", m.walls[0])).toMatchObject({ op: "remove_wall", target: { handles: ["A", "B"] } });
  expect(setOpeningOp("e4", m.openings[0], { height: 1000 })).toEqual({
    op: "set_opening", id: "e4", target: { kind: "window", start: [1000, 100], end: [2200, 100], handles: ["M1"] }, kind: "window", start: [1000, 100], end: [2200, 100], height: 1000,
  });
  expect(removeOpeningOp("e5", m.openings[0]).op).toBe("remove_opening");
  expect(renameRoomOp("e6", m.rooms[0], "  Kitchen ")).toMatchObject({ op: "rename_room", point: [2000, 2500], name: "Kitchen" });
  expect(renameRoomOp("e6", m.rooms[0], "  ")).toBeNull();
});

test("ids continue after the highest existing one", () => {
  expect(nextId([])).toBe("e1");
  expect(nextId([{ id: "e1" }, { id: "e7" }, { id: "x" }])).toBe("e8");
});

test("undo and redo walk the pending list; a new op drops the redo tail; the server limit is respected", () => {
  const [a, b, c] = ["e1", "e2", "e3"].map((id) => removeWallOp(id, m.walls[0]));
  let h = push(push(EMPTY_HISTORY, a), b);
  expect(h.done.map((o) => o.id)).toEqual(["e1", "e2"]);
  h = undo(h);
  expect([h.done.map((o) => o.id), h.undone.map((o) => o.id)]).toEqual([["e1"], ["e2"]]);
  expect(redo(h).done.map((o) => o.id)).toEqual(["e1", "e2"]);
  h = push(h, c);
  expect(h.undone).toEqual([]);
  expect(undo(EMPTY_HISTORY)).toBe(EMPTY_HISTORY);
  expect(redo(EMPTY_HISTORY)).toBe(EMPTY_HISTORY);
  expect(canAdd(EDIT.maxEdits - 2, h)).toBe(false);
  expect(canAdd(0, h)).toBe(true);
});

test("preview: a moved wall carries its opening, a removed wall takes it, added things appear, rooms are renamed", () => {
  const moved = applyOps(m, [setWallOp("e1", m.walls[0], { start: [0, 600], end: [8000, 600] })!]);
  expect(moved.walls[0]).toMatchObject({ id: "wall-001", start: [0, 600], handles: ["e1"] });
  expect(moved.openings[0]).toMatchObject({ start: [1000, 600], end: [2200, 600] });
  expect(applyOps(m, [removeWallOp("e1", m.walls[0])]).openings).toEqual([]);
  const added = applyOps(m, [addWallOp("e1", [6000, 200], [6000, 4800])!, dragOpeningOp("e2", m.walls[0], "door", [4550, 100], [5450, 100], m.openings)!, removeOpeningOp("e3", m.openings[0])]);
  expect(added.walls.map((w) => w.id)).toEqual(["wall-001", "wall-002", "new-e1"]);
  expect(added.openings.map((o) => [o.id, o.kind, o.wall_id])).toEqual([["new-e2", "door", "wall-001"]]);
  expect(applyOps(m, [renameRoomOp("e1", m.rooms[1], "Hall")!]).rooms[1]).toMatchObject({ name: "Hall", name_source: "user_modified" });
  // a second op targets the first one's result (its handle is the op id), as on the server
  const twice = applyOps(m, [setWallOp("e1", m.walls[1], { start: [3000, 200], end: [3000, 4800] })!]);
  const again = applyOps(twice, [setWallOp("e2", twice.walls[1], { start: [3200, 200], end: [3200, 4800] })!]);
  expect(again.walls[1]).toMatchObject({ start: [3200, 200], handles: ["e2"] });
  // a stale target changes nothing
  expect(applyOps(m, [removeWallOp("e9", { ...m.walls[0], handles: ["Z"] })])).toEqual(m);
});

test("inspector rows put the source next to the edited value", () => {
  const now = applyOps(m, [setWallOp("e1", m.walls[1], { start: [3000, 200], end: [3000, 4800] }, 300)!]);
  const rows = inspectorRows(m, now, { kind: "wall", id: "wall-002" });
  expect(rows.find((r) => r.label === "Start (mm)")).toEqual({ label: "Start (mm)", source: "4000, 200", edited: "3000, 200", changed: true });
  expect(rows.find((r) => r.label === "Thickness (mm)")).toMatchObject({ source: "200", edited: "300", changed: true });
  expect(rows.find((r) => r.label === "End (mm)")).toMatchObject({ changed: true });
  const op = inspectorRows(m, m, { kind: "opening", id: "opening-001" });
  expect(op.find((r) => r.label === "Offset on wall (mm)")).toMatchObject({ source: "1000", edited: "1000", changed: false });
  const added = applyOps(m, [addWallOp("e1", [6000, 200], [6000, 4800])!]);
  expect(inspectorRows(m, added, { kind: "wall", id: "new-e1" })[0]).toMatchObject({ source: "(new)", changed: true });
  expect(inspectorRows(m, m, { kind: "room", id: "room-001" })).toEqual([{ label: "Name", source: "Room 1", edited: "Room 1", changed: false }]);
});

test("inspector fields: any direction with a length, openings must lie in their wall", () => {
  expect(wallFromFields({ sx: "0", sy: "0", ex: "1000", ey: "0", thickness: "200" })).toEqual({ ok: true, value: { start: [0, 0], end: [1000, 0], thickness: 200 } });
  expect(wallFromFields({ sx: "0", sy: "0", ex: "1000", ey: "100", thickness: "200" })).toMatchObject({ ok: true });
  expect(wallFromFields({ sx: "0", sy: "0", ex: "10", ey: "0", thickness: "200" })).toMatchObject({ ok: false });
  expect(wallFromFields({ sx: "0", sy: "0", ex: "x", ey: "0", thickness: "200" })).toMatchObject({ ok: false });
  expect(wallFromFields({ sx: "0", sy: "0", ex: "1000", ey: "0", thickness: "0" })).toMatchObject({ ok: false });
  const host = m.walls[0];
  expect(openingFromFields(host, { offset: "500", width: "900", height: "", sill: "" })).toEqual({ ok: true, value: { start: [500, 100], end: [1400, 100] } });
  expect(openingFromFields(host, { offset: "500", width: "900", height: "2000", sill: "0" })).toMatchObject({ ok: true, value: { height: 2000, sill_height: 0 } });
  expect(openingFromFields(host, { offset: "7500", width: "900", height: "", sill: "" })).toMatchObject({ ok: false });
  expect(openingFromFields(host, { offset: "0", width: "900", height: "-1", sill: "" })).toMatchObject({ ok: false });
});

test("toEditModel reads the overlay and refuses data from before editing support", () => {
  const d: OverlayData = {
    floor_id: "f", unit: "mm", source: { segments: [], total: 0, truncated: false },
    model: {
      walls: [{ id: "wall-001", start: [0, 100], end: [8000, 100], thickness: 200, handles: ["A"], provenance: "source_extracted" }],
      junctions: [], boundaries: [],
      openings: [{ id: "opening-001", kind: "door", start: [1000, 100], end: [1900, 100], inferred: false, wall_id: "wall-001", width: 900, height: 2100, sill: 0, provenance: "source_extracted", handles: ["M"] }],
      rooms: [{ id: "room-001", polygon: [[0, 0], [1, 0], [1, 1]], name: "R", name_source: "defaulted", area: 1, label_point: [0.5, 0.2] }],
    },
  };
  expect(toEditModel(d)?.openings[0]).toMatchObject({ kind: "door", wall_id: "wall-001", height: 2100 });
  expect(toEditModel({ ...d, model: { ...d.model, rooms: undefined } })).toBeNull();
  expect(toEditModel({ ...d, model: { ...d.model, walls: [{ ...d.model.walls[0], handles: undefined }] } })).toBeNull();
  expect(axisOf([0, 0], [10, 0])).toBe("h");
  expect(axisOf([0, 0], [0, 0])).toBeNull();
});

test("a click that moves nothing is not an edit: not a drag, and no-op ops are recognised", () => {
  expect(dragged([100, 100], [100, 100], 0.5)).toBe(false);
  expect(dragged([100, 100], [102, 100], 0.5)).toBe(false); // 1 px
  expect(dragged([100, 100], [110, 100], 0.5)).toBe(true); // 5 px
  const w = m.walls[1];
  expect(isNoop(setWallOp("e1", w, { start: w.start, end: w.end })!)).toBe(true);
  expect(isNoop(setWallOp("e1", w, { start: [4000, 200], end: [4000, 4800] }, 300)!)).toBe(false);
  expect(isNoop(setWallOp("e1", w, { start: [4010, 200], end: [4010, 4800] })!)).toBe(false);
  const o = m.openings[0];
  expect(isNoop(setOpeningOp("e2", o))).toBe(true);
  expect(isNoop(setOpeningOp("e2", o, { height: 1000 }))).toBe(false);
  expect(isNoop(setOpeningOp("e2", o, { kind: "door" }))).toBe(false);
  expect(isNoop(removeWallOp("e3", w))).toBe(false);
});

test("a wall move snaps by whichever end snaps nearest", () => {
  const w = m.walls[1]; // x = 4000, y 200..4800
  // moving by (-1010, 0) puts the wall at x = 2990; at 0.5 px/mm the grid is closer than any wall: delta lands on the grid
  expect(snapMove(w, [-1003, 0], m, 0.5)).toEqual([-1000, 0]);
  // the end that needs the smaller adjustment decides: start 3 mm from wall-001's y = 100, end 4 mm off the grid
  const near = { ...w, start: [4000, 103] as [number, number], end: [4000, 4704] as [number, number] };
  expect(snapMove(near, [0, 0], m, 0.5)).toEqual([0, -3]);
  const far = { ...w, start: [4000, 112] as [number, number], end: [4000, 4704] as [number, number] };
  expect(snapMove(far, [0, 0], m, 0.5)).toEqual([0, -4]);
});

test("dragging along a wall draws an opening: snapped, clamped to the wall and the free gap, minimum size", () => {
  const host = m.walls[0]; // x 0..8000, window at 1000..2200
  expect(dragOpeningOp("e1", host, "door", [3003, 100], [3907, 100], m.openings)).toMatchObject({ op: "add_opening", kind: "door", start: [3000, 100], end: [3910, 100] });
  expect(dragOpeningOp("e1", host, "door", [3900, 100], [3000, 100], m.openings)).toMatchObject({ start: [3000, 100], end: [3900, 100] }); // either direction
  expect(dragOpeningOp("e1", host, "window", [2500, 100], [-500, 100], m.openings)).toMatchObject({ start: [2200, 100], end: [2500, 100] }); // stops at the window
  expect(dragOpeningOp("e1", host, "door", [7500, 100], [9000, 100], m.openings)).toMatchObject({ start: [7500, 100], end: [8000, 100] }); // wall end
  expect(dragOpeningOp("e1", host, "door", [1500, 100], [1900, 100], m.openings)).toBeNull(); // pressed on an opening
  expect(dragOpeningOp("e1", host, "door", [3000, 100], [3100, 100], m.openings)).toBeNull(); // too short
  expect(dragOpeningOp("e1", host, "window", [3000, 100], [4000, 100], [], { height: 1100, sill_height: 900 })).toMatchObject({ height: 1100, sill_height: 900 });
});

test("tool height/sill fields: empty = project default, a door's sill is 0, bad numbers refused", () => {
  expect(openingDims("window", "", "")).toEqual({ ok: true, value: {} });
  expect(openingDims("window", "1100", "900")).toEqual({ ok: true, value: { height: 1100, sill_height: 900 } });
  expect(openingDims("door", "2000", "500")).toEqual({ ok: true, value: { height: 2000, sill_height: 0 } });
  expect(openingDims("window", "-1", "")).toMatchObject({ ok: false });
  expect(openingDims("window", "1100", "x")).toMatchObject({ ok: false });
});

test("an open passage has no sill and no swing", () => {
  expect(openingDims("opening", "2000", "500")).toEqual({ ok: true, value: { height: 2000 } });
  const o = m.openings[0];
  const op = setOpeningOp("e1", o, { kind: "opening", sill_height: 900, swing: { hinge: "start", side: "left" } });
  expect(op).not.toHaveProperty("sill_height");
  expect(op).not.toHaveProperty("swing");
  const [open] = applyOps(m, [op]).openings; // the window's height does not carry over
  expect(open).toMatchObject({ kind: "opening", sill: 0, height: null, swing: null });
  expect(applyOps(m, [op, setOpeningOp("e2", open, { kind: "window" })]).openings[0]).toMatchObject({ kind: "window", sill: null, height: null });
});

test("sliding an opening stops at its neighbours on the same wall", () => {
  const host = m.walls[0];
  const a = m.openings[0]; // 1200 wide at x 1000..2200 on the host
  const wall_id = a.wall_id;
  const b = { ...a, id: "other", start: [3000, 100] as [number, number], end: [3800, 100] as [number, number], wall_id };
  expect(slideOpening(a, host, [5000, 0], [a, b])).toEqual({ start: [1800, 100], end: [3000, 100] }); // 1000 + 800 gap
  expect(slideOpening(b, host, [-5000, 0], [a, b])).toEqual({ start: [2200, 100], end: [3000, 100] });
});

test("a read swing becomes hinge and side against start -> end; flipping changes one thing", () => {
  expect(swingOf([0, 0], [900, 0], { hinge: "start", opens_toward: "+y" })).toEqual({ hinge: "start", side: "left" });
  expect(swingOf([0, 0], [900, 0], { hinge: "end", opens_toward: "-y" })).toEqual({ hinge: "end", side: "right" });
  expect(swingOf([3250, 1000], [3250, 1900], { hinge: "start", opens_toward: "-x" })).toEqual({ hinge: "start", side: "left" });
  expect(swingOf([0, 0], [500, 500], { hinge: "start", side: "right" })).toEqual({ hinge: "start", side: "right" });
  expect(swingOf([0, 0], [900, 0], null)).toBeNull();
  expect(swingOf([0, 0], [900, 0], { hinge: "start", opens_toward: "up" })).toBeNull();
  expect(flippedSwing({ hinge: "start", side: "left" }, "hinge")).toEqual({ hinge: "end", side: "left" });
  expect(flippedSwing({ hinge: "start", side: "left" }, "side")).toEqual({ hinge: "start", side: "right" });
});

test("a door flip is a set_opening with the swing, shows in the preview and undoes", () => {
  const door = { id: "opening-002", kind: "door" as const, start: [5000, 100] as [number, number], end: [5900, 100] as [number, number], wall_id: "wall-001", width: 900, height: 2100, sill: 0, provenance: "source_extracted", handles: ["M2"], swing: { hinge: "start" as const, side: "left" as const } };
  const base: EditModel = { ...m, openings: [...m.openings, door] };
  const op = setOpeningOp("e1", door, { swing: flippedSwing(door.swing, "hinge") });
  expect(op).toMatchObject({ op: "set_opening", start: door.start, end: door.end, swing: { hinge: "end", side: "left" } });
  expect(isNoop(op)).toBe(false);
  expect(applyOps(base, [op]).openings.find((o) => o.id === "opening-002")?.swing).toEqual({ hinge: "end", side: "left" });
  expect(applyOps(base, []).openings.find((o) => o.id === "opening-002")?.swing).toEqual(door.swing); // undo = the op list without it
  expect(isNoop(setOpeningOp("e2", door))).toBe(true); // no swing given: still a no-op
});

test("the door symbol hangs at the hinge and opens to its side", () => {
  const s = doorSymbol({ start: [0, 0], end: [900, 0], swing: { hinge: "start", side: "left" } })!;
  expect(s.hinge).toEqual([0, 0]);
  expect(s.closed[0]).toBeCloseTo(900); expect(s.closed[1]).toBeCloseTo(0);
  expect(s.open[0]).toBeCloseTo(0); expect(s.open[1]).toBeCloseTo(900); // left of +x, y up
  const e = doorSymbol({ start: [0, 0], end: [900, 0], swing: { hinge: "end", side: "right" } })!;
  expect(e.hinge).toEqual([900, 0]);
  expect(e.open[0]).toBeCloseTo(900); expect(e.open[1]).toBeCloseTo(-900); // hinge at the end, leaf toward -y
  expect(doorSymbol({ start: [0, 0], end: [900, 0], swing: null })).toBeNull();
});

test("a double door keeps its second leaf when flipped, and its symbol hangs at the other end", () => {
  const o = { start: [0, 0] as [number, number], end: [1000, 0] as [number, number], swing: swingOf([0, 0], [1000, 0], { hinge: "start", opens_toward: "+y", second_leaf: 0.3 }) };
  expect(o.swing).toEqual({ hinge: "start", side: "left", second_leaf: 0.3 });
  expect(flippedSwing(o.swing!, "hinge")).toEqual({ hinge: "end", side: "left", second_leaf: 0.3 });
  const [a, b] = [doorSymbol(o)!, doorSymbol(o, true)!];
  expect([a.hinge, a.closed[0], a.open[1]]).toEqual([[0, 0], expect.closeTo(700), expect.closeTo(700)]);
  expect([b.hinge, b.closed[0], b.open[1]]).toEqual([[1000, 0], expect.closeTo(700), expect.closeTo(300)]);
  expect(doorSymbol({ ...o, swing: { hinge: "start", side: "left" } }, true)).toBeNull();
});
