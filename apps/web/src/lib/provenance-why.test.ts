import { expect, test } from "vitest";
import { issuesFor, planElement, whyIssue, whySource } from "./provenance-why";
import { PROVENANCE_LABEL, type ElementData, type OpeningData } from "./selection";

test("every provenance tag is explained; an unknown one is called unknown", () => {
  for (const tag of Object.keys(PROVENANCE_LABEL)) expect(whySource(tag)).not.toContain("Unknown");
  for (const tag of ["guessed", "toString"]) expect(whySource(tag)).toContain(`Unknown source tag "${tag}"`);
});

test("issue codes use the catalogue; unknown codes are not guessed", () => {
  expect(whyIssue("wall_height_defaulted").title).toBe("Wall height assumed");
  for (const code of ["brand_new_code", "constructor"]) expect(whyIssue(code).title).toBe(`Unknown issue code "${code}"`);
});

test("only issues naming one of the element's source entities belong to it", () => {
  const issue = (code: string, handle: string) => ({ code, severity: "warning" as const, message: code, sources: [{ layer: "A-WALL", entity_handle: handle }] });
  expect(issuesFor(["A-WALL:1A"], [issue("a", "1A"), issue("b", "2B"), { ...issue("c", "1A"), sources: [] }]).map((i) => i.code)).toEqual(["a"]);
  expect(issuesFor([], [issue("a", "1A")])).toEqual([]);
});

test("a plan selection is described from the canonical floor; a missing id gives null", () => {
  const m = { value: 1, unit: "mm", source: "inferred" as const };
  const opening = { id: "o1", kind: "window", wall_id: "w1", offset: m, width: m, height: m, sill_height: m, sources: [] } as unknown as OpeningData;
  const floor = { walls: [{ id: "w1", type: "wall", thickness: m, height: null, sources: [{ layer: "A-WALL", entity_handle: "1A" }] } as ElementData], openings: [opening] };
  const wall = planElement(floor, { kind: "wall", id: "w1" })!;
  expect(wall.sources).toEqual(["A-WALL:1A"]);
  expect(wall.rows).toContainEqual({ label: "Openings hosted", value: "1" });
  expect(planElement(floor, { kind: "opening", id: "o1" })?.title).toBe("Window opening");
  expect(planElement(floor, { kind: "wall", id: "new-e1" })).toBeNull();
  expect(planElement(floor, { kind: "room", id: "r1" })).toBeNull();
});
