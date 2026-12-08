import { expect, test } from "vitest";
import { bakeItems, sceneKey } from "./bake";
import { buildFurniture } from "./furniture";
import { furnish, type FloorIn, type Pt } from "./furnish";
import { createChoices, parseFurnishAs, withChoices, type FurnishMap } from "./furnish-as";

const rect = (x: number, y: number, w: number, h: number): Pt[] => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
const floor: FloorIn = {
  rooms: [
    { id: "room-001", name: "Room 1", name_source: "defaulted", polygon: rect(0, 0, 3000, 2500) },
    { id: "room-002", name: "Bedroom", polygon: rect(4000, 0, 4000, 4000) },
  ],
  openings: [],
};
const store = { type: "store", source: "user_provided", at: [100, 100] } as const;
const map: FurnishMap = { "floor-0/room-001": { ...store, at: [100, 100] } };

test("a chosen type furnishes the empty room; the name and the input stay as they were", () => {
  const before = JSON.stringify(floor);
  const r = furnish(withChoices(floor, "floor-0", map));
  expect(r.skipped).toEqual([]);
  expect(r.chosen).toEqual([{ room: "room-001", name: "Room 1", type: "store", fitted: true }]);
  const own = r.pieces.filter((p) => p.room === "room-001");
  expect(own.map((p) => p.kind)).toEqual(expect.arrayContaining(["shelving", "boxes"]));
  expect(own.every((p) => p.source === "inferred" || p.source === "defaulted")).toBe(true);
  expect(JSON.stringify(floor)).toBe(before);
  expect(furnish(floor).skipped.map((s) => s.room)).toEqual(["room-001"]); // never guessed without a choice
});

test("a choice is dropped for another floor, a renumbered room or a room whose name says what it is", () => {
  expect(furnish(withChoices(floor, "floor-1", map)).chosen).toEqual([]);
  expect(furnish(withChoices(floor, "floor-0", { "floor-0/room-001": { ...store, at: [9000, 100] } })).chosen).toEqual([]);
  const named = furnish(withChoices(floor, "floor-0", { "floor-0/room-002": { ...store, at: [4100, 100] } }));
  expect(named.chosen).toEqual([]);
  expect(named.pieces.some((p) => p.kind === "bed")).toBe(true);
});

test("the bake key follows the choice", async () => {
  const key = async (m: FurnishMap) => sceneKey(bakeItems(buildFurniture(withChoices(floor, "floor-0", m), 0).group, new Set()));
  const empty = await key({});
  const stored = await key(map);
  expect(stored).not.toBe(empty);
  expect(await key({ "floor-0/room-001": { ...map["floor-0/room-001"], type: "study" } })).not.toBe(stored);
});

test("only well-formed saved choices are read", () => {
  expect(parseFurnishAs({ a: store, b: { ...store, type: "garage" }, c: { ...store, at: [1] }, d: null, e: { type: "hall" } })).toEqual({ a: store });
  expect(parseFurnishAs(undefined)).toEqual({});
});

test("quick changes save in order; a failed save drops only its own change; a refresh waits", async () => {
  let shown: FurnishMap = {};
  const errors: string[] = [], sent: string[] = [];
  const c = createChoices((m) => (shown = m), (e) => errors.push(e));
  let release!: () => void;
  const gate = new Promise<void>((r) => (release = r));
  const a = c.set("floor-0/room-001", "study", async () => {
    await gate;
    sent.push("a");
    return { ok: true, furnish_as: { "floor-0/room-001": { ...store, type: "study", at: [1, 1] } } };
  });
  // a second floor's room, chosen while the first save is still on its way
  const b = c.set("floor-1/room-001", "hall", async () => {
    sent.push("b");
    return { ok: false, message: "offline" };
  });
  c.reset({}); // a refresh that left before the saves: ignored
  expect(Object.keys(shown)).toEqual(["floor-0/room-001", "floor-1/room-001"]);
  release();
  await Promise.all([a, b]);
  expect(sent).toEqual(["a", "b"]);
  expect(errors).toEqual(["offline"]);
  expect(Object.keys(shown)).toEqual(["floor-0/room-001"]);
  await c.set("floor-0/room-001", null, async () => ({ ok: false, message: "no" }));
  expect(shown["floor-0/room-001"].type).toBe("study"); // "Leave empty" that failed: the room keeps its furniture
});
