import { expect, test } from "vitest";
import { actionOf, focusSelector, groupIssues, levelOf, problemCount, summarize } from "./issues";
import type { Issue } from "./api";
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

test("info is quiet: the tab badge and the summary count it apart", () => {
  const all = [iss("roof_shape_unsupported"), iss("corner_square_inferred"), iss("roof_without_walls")];
  expect(problemCount(all)).toBe(1);
  expect(summarize(all)).toMatchObject({ warning: 1, info: 2, total: 3 });
  expect(groupIssues(all).map((g) => g.level)).toEqual(["warning", "info", "info"]);
});
