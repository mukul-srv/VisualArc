import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test } from "vitest";
import { actionOf, catalogEntry, focusSelector } from "./issues";
test("fix actions map issue codes to the control to focus", () => {
  expect(actionOf("unmapped_layer")?.kind).toBe("layer");
  expect(focusSelector(actionOf("unmapped_layer")!)).toContain("Layer conventions");
  expect(focusSelector(actionOf("wall_height_missing")!)).toBe("#f-wallHeight");
  expect(focusSelector(actionOf("units_missing")!)).toBe("#f-units");
  expect(actionOf("floor_split_unconfirmed")?.kind).toBe("split");
  expect(actionOf("unpaired_segment")).toBeUndefined();
});

test("every terrace issue code the engine can emit has a catalog entry", () => {
  const dir = path.resolve(import.meta.dirname, "../../../../services/api/src/api/engine");
  const src = ["geometry2d/terrace.py", "geometry3d/roof_parts.py", "exporters/ifc.py"].map((f) => readFileSync(path.join(dir, f), "utf8")).join("\n");
  const codes = new Set([...src.matchAll(/"(terrace_[a-z_]+|ifc_railing_proxy)"/g)].map((m) => m[1]));
  expect(codes.size).toBeGreaterThanOrEqual(6);
  for (const c of codes) expect(catalogEntry(c), c).toBeDefined();
});
