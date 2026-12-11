import { describe, expect, it } from "vitest";
import { defaultedValues, typedValues } from "./defaulted";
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
