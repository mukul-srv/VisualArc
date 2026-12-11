import { expect, test } from "vitest";
import type { Piece, RoomIn } from "./furnish";
import {
  applyFurnitureOps, createFurnitureEdits, fits, innerPoint, keepInRoom, parseFurniture, pushOp, resetRoom, slotKinds, swapOptions, undoOp, type FurnitureOp,
} from "./furniture-edits";

const room = (id: string, x0: number, x1: number): RoomIn => ({ id, name: "Living", polygon: [[x0, 0], [x1, 0], [x1, 4000], [x0, 4000]] });
const A = room("room-001", 0, 4000), B = room("room-002", 4000, 8000);
const sofa: Piece = { id: "room-001-sofa-0", room: "room-001", kind: "sofa", x: 2000, y: 500, rot: Math.PI / 2, w: 2100, d: 900, h: 800, source: "inferred" };
const lamp: Piece = { id: "room-002-floor-lamp-0", room: "room-002", kind: "floor-lamp", x: 7000, y: 3000, rot: 0, w: 300, d: 300, h: 1600, source: "inferred" };
const base = { pieces: [sofa, lamp] };
const at = innerPoint(A);

test("move and swap make the piece user_provided; others stay untouched", () => {
  const ops: FurnitureOp[] = [
    { op: "move", piece: sofa.id, at, x: 1500, y: 2000, rot: 0 },
    { op: "swap", piece: sofa.id, at, kind: "armchair", model: "armchair-2.glb" },
  ];
  const { pieces, dropped } = applyFurnitureOps(base, ops, [A, B], [{ kind: "armchair", file: "armchair-2.glb" }] as never);
  expect(dropped).toEqual([]);
  expect(pieces[0]).toMatchObject({ x: 1500, y: 2000, kind: "armchair", model: "armchair-2.glb", source: "user_provided", w: 800, d: 800 });
  expect(pieces[1]).toEqual(lamp);
  expect(base.pieces[0]).toEqual(sofa); // the input is not changed
});

test("a plain swap drops an earlier model choice; delete removes; later ops on a deleted piece are dropped", () => {
  const ops: FurnitureOp[] = [
    { op: "swap", piece: sofa.id, at, kind: "sofa", model: "sofa-1.glb" },
    { op: "swap", piece: sofa.id, at, kind: "bench" },
    { op: "delete", piece: sofa.id, at },
    { op: "move", piece: sofa.id, at, x: 1, y: 1, rot: 0 },
  ];
  const { pieces, dropped } = applyFurnitureOps(base, ops, [A, B]);
  expect(pieces).toEqual([lamp]);
  expect(dropped).toEqual([{ op: ops[3], why: "piece_gone" }]);
  expect(applyFurnitureOps(base, ops.slice(0, 2), [A, B]).pieces[0]).not.toHaveProperty("model");
});

test("an op whose room no longer holds its point is dropped, never applied to another room", () => {
  const moved: FurnitureOp = { op: "move", piece: sofa.id, at: [6000, 2000], x: 1500, y: 2000, rot: 0 }; // `at` now lies in room B
  const gone: FurnitureOp = { op: "move", piece: "room-009-sofa-0", at, x: 1, y: 1, rot: 0 };
  const { pieces, dropped } = applyFurnitureOps(base, [moved, gone], [A, B]);
  expect(pieces).toEqual(base.pieces);
  expect(dropped.map((d) => d.why)).toEqual(["room_changed", "piece_gone"]);
  // the room's outline moved away from the point
  expect(applyFurnitureOps(base, [{ ...moved, at }], [room("room-001", 3000, 3500), B]).dropped.map((d) => d.why)).toEqual(["room_changed"]);
});

test("a swap to a kind outside the piece's slot is dropped", () => {
  const op: FurnitureOp = { op: "swap", piece: sofa.id, at, kind: "toilet" };
  expect(applyFurnitureOps(base, [op], [A, B])).toEqual({ pieces: base.pieces, dropped: [{ op, why: "kind_changed" }] });
});

test("add: lands in the room holding room_at, kept inside it, user_provided; duplicates and roomless points drop", () => {
  const add = (id: string, p: [number, number], x: number, y: number): FurnitureOp => ({ op: "add", id, room_at: p, kind: "desk", x, y, rot: 0 });
  const ops = [add("user-1", at, 99999, 99999), add("user-1", at, 1000, 1000), add("user-2", [-500, -500], 0, 0)];
  const { pieces, dropped } = applyFurnitureOps(base, ops, [A, B]);
  const p = pieces.find((x) => x.id === "user-1")!;
  expect(p).toMatchObject({ room: "room-001", kind: "desk", source: "user_provided", w: 1400, d: 700 });
  expect(fits(A, p)).toBe(true);
  expect(dropped.map((d) => d.why)).toEqual(["id_taken", "no_room"]);
});

test("keepInRoom pulls a footprint back in; innerPoint is inside", () => {
  const out = keepInRoom(A, { x: 5000, y: 2000, rot: 0, w: 1400, d: 700 });
  expect(fits(A, { ...out, rot: 0, w: 1400, d: 700 })).toBe(true);
  expect(keepInRoom(A, { x: 2000, y: 2000, rot: 0, w: 1400, d: 700 })).toEqual({ x: 2000, y: 2000 });
  const L: RoomIn = { id: "L", name: "", polygon: [[0, 0], [4000, 0], [4000, 1000], [1000, 1000], [1000, 4000], [0, 4000]] };
  const c = innerPoint(L);
  expect(c[0] >= 0 && c[1] >= 0 && (c[0] <= 1000 || c[1] <= 1000)).toBe(true);
});

test("undo, same-piece move merging and room reset", () => {
  const m1: FurnitureOp = { op: "move", piece: sofa.id, at, x: 1, y: 1, rot: 0 };
  const m2 = { ...m1, x: 2 };
  const d: FurnitureOp = { op: "delete", piece: lamp.id, at: innerPoint(B) };
  expect(pushOp(pushOp([], m1), m2)).toEqual([m2]);
  expect(pushOp([m1, d], m2)).toEqual([m1, d, m2]);
  expect(undoOp([m1, d])).toEqual([m1]);
  expect(resetRoom([m1, d], A)).toEqual([d]);
});

test("swap options: same-slot kinds, then catalogue models of each", () => {
  expect(slotKinds("sofa")).toEqual(["sofa", "armchair", "bench"]);
  const index = [{ kind: "sofa", file: "s.glb" }, { kind: "bench", file: "b.glb" }, { kind: "bed", file: "x.glb" }] as never;
  expect(swapOptions("sofa", index).map((o) => [o.kind, o.model])).toEqual([["sofa", undefined], ["sofa", "s.glb"], ["armchair", undefined], ["bench", undefined], ["bench", "b.glb"]]);
  expect(swapOptions("bed", null)).toEqual([{ kind: "bed", label: "bed" }]);
});

test("parseFurniture keeps only well-formed ops", () => {
  const good = { op: "delete", piece: "a", at: [1, 2] };
  const bad = [{ op: "move" }, { op: "swap", piece: "a", at: [1, 2], kind: "piano" }, { op: "swap", piece: "a", at: [1, 2], kind: "sofa", model: 7 }, null];
  expect(parseFurniture({ f: [good, ...bad], g: [{ op: "x" }] })).toEqual({ f: [good] });
});

test("edits: a quick second change is shown at once and saved after the first; a failure falls back to the server's list", async () => {
  const shown: number[] = [];
  const failures: string[] = [];
  const e = createFurnitureEdits((o) => shown.push(o.length), (m) => failures.push(m));
  const del = (n: number): FurnitureOp[] => Array.from({ length: n }, (_, i) => ({ op: "delete", piece: `p${i}`, at: [1, 1] }));
  const sent: number[] = [];
  let release!: () => void;
  const gate = new Promise<void>((r) => (release = r));
  const put = (o: FurnitureOp[]) => (sent.push(o.length), (sent.length === 1 ? gate : Promise.resolve()).then(() => ({ ok: true as const, furniture: { f: o } })));
  const a = e.set(del(1), put, "f");
  await Promise.resolve(); // the first save is on its way
  const b = e.set(del(2), put, "f");
  expect(shown).toEqual([1, 2]);
  e.reset(del(0)); // a load while saving is ignored
  release();
  await Promise.all([a, b]);
  expect(sent).toEqual([1, 2]);
  expect(e.ops).toHaveLength(2);

  await e.set(del(3), async () => ({ ok: false as const, message: "busy" }), "f");
  expect(failures).toEqual(["busy"]);
  expect(e.ops).toHaveLength(2);
  expect(shown.at(-1)).toBe(2);
});

test("a swap to a model that is not in the catalogue is dropped, not used", () => {
  const [ok, bad] = [{ op: "swap", piece: sofa.id, at, kind: "sofa", model: "sofa-1.glb" }, { op: "swap", piece: sofa.id, at, kind: "sofa", model: "../../x" }] as FurnitureOp[];
  const catalogue = [{ kind: "sofa", file: "sofa-1.glb" }] as never;
  const r = applyFurnitureOps(base, [ok, bad], [A, B], catalogue);
  expect(r.dropped).toEqual([{ op: bad, why: "model_unknown" }]);
  expect(r.pieces[0].model).toBe("sofa-1.glb");
});

test("a swap with a model waits while the catalogue loads, and is dropped when it could not be loaded", () => {
  const op: FurnitureOp = { op: "swap", piece: sofa.id, at, kind: "sofa", model: "sofa-1.glb" };
  expect(applyFurnitureOps(base, [op], [A, B])).toEqual({ pieces: base.pieces, dropped: [] });
  expect(applyFurnitureOps(base, [op], [A, B], null)).toEqual({ pieces: base.pieces, dropped: [{ op, why: "model_unknown" }] });
});

test("later ops reach a piece added earlier in the same list, and each piece keeps its own order", () => {
  const add: FurnitureOp = { op: "add", id: "user-1", room_at: at, kind: "desk", x: 1500, y: 1500, rot: 0 };
  const ops: FurnitureOp[] = [
    add,
    { op: "move", piece: "user-1", at, x: 2500, y: 2500, rot: 1 },
    { op: "swap", piece: "user-1", at, kind: "island" },
    { op: "move", piece: lamp.id, at: innerPoint(B), x: 7100, y: 3100, rot: 0 },
    { op: "delete", piece: sofa.id, at },
    { op: "move", piece: "user-1", at, x: 2000, y: 2000, rot: 2 },
  ];
  const { pieces, dropped } = applyFurnitureOps(base, ops, [A, B]);
  expect(dropped).toEqual([]);
  expect(pieces.map((p) => p.id)).toEqual([lamp.id, "user-1"]);
  expect(pieces[0]).toMatchObject({ x: 7100, y: 3100, source: "user_provided" });
  expect(pieces[1]).toMatchObject({ kind: "island", x: 2000, y: 2000, rot: 2 });
  const gone = applyFurnitureOps(base, [add, { op: "delete", piece: "user-1", at }, { op: "move", piece: "user-1", at, x: 1, y: 1, rot: 0 }], [A, B]);
  expect(gone.dropped.map((d) => d.why)).toEqual(["piece_gone"]);
});

test("a reset during a save is applied once the queue drains if the save failed, and ignored if it succeeded", async () => {
  const del = (n: number): FurnitureOp[] => Array.from({ length: n }, (_, i) => ({ op: "delete", piece: `p${i}`, at: [1, 1] }));
  for (const ok of [false, true]) {
    const e = createFurnitureEdits(() => {}, () => {});
    const saving = e.set(del(1), async (o) => (ok ? { ok: true, furniture: { f: o } } : { ok: false, message: "no" }), "f");
    e.reset(del(3)); // a manifest refresh lands mid-save
    expect(e.ops).toHaveLength(1);
    await saving;
    expect(e.ops).toHaveLength(ok ? 1 : 3);
  }
});
