import { describe, expect, it } from "vitest";
import { defaultedValues, renameOps, typedValues, unnamedRooms } from "./defaulted";
import type { OverlayData } from "./overlay";
import type { Floor } from "./project";
import type { ProjectParam } from "./projects";

const floor = (id: string, source: "defaulted" | "user_provided") => ({ id, name: id.toUpperCase(), generation_id: id, elevation: { value: 0, unit: "mm", source } }) as Floor;
const params: Record<string, ProjectParam> = {
  wall_height: { value: 2700, unit: "mm", source: "defaulted" },
  ceiling_height: { value: 2400, unit: "mm", source: "user_provided" },
};

describe("defaulted list", () => {
  it("lists only defaulted values and leaves IFC floors out", () => {
    const d = defaultedValues([floor("a", "defaulted"), floor("b", "user_provided"), floor("i", "defaulted")], params, new Set(["i"]));
    expect(d.heights.map((h) => h.key)).toEqual(["wall_height"]);
    expect(d.elevations.map((e) => e.floorId)).toEqual(["a"]);
    expect(defaultedValues([floor("i", "defaulted")], params, new Set(["i"]))).toEqual({ heights: [], elevations: [] });
  });
  it("sends only what was typed and rejects bad numbers", () => {
    const d = defaultedValues([floor("a", "defaulted")], params, new Set());
    expect(typedValues(d, { wall_height: " ", a: "" })).toEqual({ ok: true, values: {} });
    expect(typedValues(d, { wall_height: "3000", a: "-150" })).toEqual({ ok: true, values: { wall_height: 3000, elevations: { a: -150 } } });
    expect(typedValues(d, { wall_height: "0" }).ok).toBe(false);
    expect(typedValues(d, { a: "x" }).ok).toBe(false);
  });
});

describe("unnamed rooms", () => {
  const room = (id: string, name: string, name_source: string) => ({ id, name, name_source, area: { value: 4e6 } });
  const overlay = {
    model: { rooms: [{ id: "r1", name: "Room 1", name_source: "defaulted", label_point: [1, 2] }] },
    edits: [{ op: "rename_room", id: "e4", point: [9, 9], name: "Hall" }],
  } as unknown as OverlayData;

  it("lists defaulted names per floor, not IFC ones", () => {
    const rooms = { a: [room("r1", "Room 1", "defaulted"), room("r2", "Kitchen", "source_extracted")], b: [], i: [room("r1", "Room 1", "defaulted")] };
    const d = unnamedRooms([floor("a", "defaulted"), floor("b", "defaulted"), floor("i", "defaulted")], rooms, new Set(["i"]));
    expect(d).toEqual([{ floorId: "a", name: "A", rooms: [{ id: "r1", name: "Room 1", area: 4e6 }] }]);
  });
  it("appends renames to the stored edits and refuses a room that changed", () => {
    expect(renameOps(overlay, [{ id: "r1", current: "Room 1", name: "Study" }])).toEqual([
      overlay.edits![0], { op: "rename_room", id: "e5", point: [1, 2], name: "Study" },
    ]);
    expect(renameOps(overlay, [{ id: "r1", current: "Room 2", name: "Study" }])).toBeNull();
    expect(renameOps(overlay, [{ id: "gone", current: "Room 1", name: "Study" }])).toBeNull();
  });
});
