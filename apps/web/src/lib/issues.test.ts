import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test } from "vitest";
import { actionOf, catalogEntry, focusSelector, groupIssues, levelOf, problemCount, summarize } from "./issues";
import type { Issue } from "./api";
import { serverCodes } from "../../scripts/server-codes.mjs";
test("fix actions map issue codes to the control to focus", () => {
  expect(actionOf("unmapped_layer")?.kind).toBe("layer");
  expect(focusSelector(actionOf("unmapped_layer")!)).toContain("Layer conventions");
  expect(focusSelector(actionOf("wall_height_missing")!)).toBe("#f-wallHeight");
  expect(focusSelector(actionOf("units_missing")!)).toBe("#f-units");
  expect(actionOf("floor_split_unconfirmed")?.kind).toBe("split");
  expect(actionOf("unpaired_segment")).toBeUndefined();
});

const iss = (code: string, severity: "warning" | "blocking" = "warning") => ({ code, severity, message: "m", sources: [] }) as unknown as Issue;

test("roof fallbacks and assumptions are info; real roof problems stay warnings", () => {
  for (const c of ["roof_shape_fallback", "roof_shape_unsupported", "roof_ridge_ambiguous", "roof_style_assumed", "roof_shed_pitch_lowered", "roof_type_defaulted", "roof_pitch_defaulted", "corner_square_inferred"])
    expect(levelOf(iss(c)), c).toBe("info");
  for (const c of ["roof_without_walls", "roof_base_unknown", "roof_not_top_floor", "roof_outlines_overlap", "roof_pitch_unknown", "roof_pitch_invalid"])
    expect(levelOf(iss(c)), c).toBe("warning");
  expect(levelOf(iss("roof_shape_unsupported", "blocking"))).toBe("error");
});

test("assumed or inferred codes are info; blocking stays error", () => {
  for (const c of ["roof_type_unknown", "wall_role_inferred", "wall_gap_healed", "corner_square_inferred", "floor_boundary_inferred", "ambiguous_pairing_resolved", "elevation_defaulted", "room_name_defaulted"])
    expect(levelOf(iss(c)), c).toBe("info");
  expect(levelOf(iss("roof_type_unknown", "blocking"))).toBe("error");
});

test("info is quiet: the tab badge and the summary count it apart", () => {
  const all = [iss("roof_shape_unsupported"), iss("corner_square_inferred"), iss("roof_without_walls")];
  expect(problemCount(all)).toBe(1);
  expect(summarize(all)).toMatchObject({ warning: 1, info: 2, total: 3 });
  expect(groupIssues(all).map((g) => g.level)).toEqual(["warning", "info", "info"]);
});

test("every terrace issue code the engine can emit has a catalog entry", () => {
  const dir = path.resolve(import.meta.dirname, "../../../../services/api/src/api/engine");
  const src = ["geometry2d/terrace.py", "geometry3d/roof_parts.py", "exporters/ifc.py"].map((f) => readFileSync(path.join(dir, f), "utf8")).join("\n");
  const codes = new Set([...src.matchAll(/"(terrace_[a-z_]+|ifc_railing_proxy)"/g)].map((m) => m[1]));
  expect(codes.size).toBeGreaterThanOrEqual(6);
  for (const c of codes) expect(catalogEntry(c), c).toBeDefined();
});

test("the low-wall warning the engine emits has a calm catalog entry", () => {
  const src = readFileSync(path.resolve(import.meta.dirname, "../../../../services/api/src/api/engine/adapters/dxf/reader.py"), "utf8");
  expect(src).toContain('"wall_height_below_standard"');
  expect(catalogEntry("wall_height_below_standard")?.help).toContain("2700");
});

test("every code the server can raise has a catalogue entry", () => {
  const codes = serverCodes();
  expect(codes.length).toBeGreaterThan(100);
  expect(codes.filter((c) => !catalogEntry(c))).toEqual([]);
});

test("house style, stair room, courtyard and canopy codes have entries; assumptions are info", () => {
  for (const c of ["roof_style_assumed", "house_style_assumed", "roof_cabin_assumed", "ifc_cabin_proxy", "outdoor_area_inferred", "canopy_assumed"])
    expect(catalogEntry(c) && levelOf(iss(c)), c).toBe("info");
  for (const c of ["roof_cabin_skipped", "roof_courtyard_flat", "roof_courtyard_skipped", "facade_sunshade_skipped", "canopy_skipped"])
    expect(catalogEntry(c) && levelOf(iss(c)), c).toBe("warning");
});
