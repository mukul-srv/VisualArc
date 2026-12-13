import { expect, test } from "vitest";
import type { DrawingScale, Issue } from "./api";
import { checkHandles, commonScale, measuredRatio, parseRatio, scaleLabel, suggestedScale } from "./scale";
import { refreshRows, initialRows, type FloorCandidate } from "./split";

const s = (ratio: number, units: string | null = null): DrawingScale => ({ ratio, units, source: "inferred" });
const issue = (code: string, handle: string, value?: string): Issue => ({
  code, severity: "warning", message: code, sources: [{ format: "dxf", layer: "0", entity_handle: handle }],
  ...(value ? { suggestions: [{ kind: "scale" as const, value, label: value }] } : {}),
});

test("ratio input accepts only what the API accepts", () => {
  expect(["96", " 1 ", "100000"].map(parseRatio)).toEqual([96, 1, 100000]);
  expect(["", "0", "-2", "100001", "abc"].map(parseRatio)).toEqual([null, null, null, null, null]);
});

test("labels: 1:N, a units correction, as drawn, mixed", () => {
  expect(scaleLabel(s(96.00000000000016))).toBe("scale 1:96");
  expect(scaleLabel(s(1000, "m"))).toBe("read in m");
  expect(scaleLabel(null)).toBe("scale as drawn");
  expect(commonScale([s(96), s(96.000001)])).toEqual(s(96));
  expect(commonScale([null, undefined])).toBeNull();
  expect(commonScale([s(96), s(50)])).toBe("mixed");
  expect(commonScale([s(96), null])).toBe("mixed");
});

test("two clicked points give the ratio that makes them the real length", () => {
  expect(measuredRatio(96, [0, 0], [3000, 4000], 10000)).toBe(192);
  expect(measuredRatio(96, [0, 0], [0, 0], 10000)).toBeNull();
  expect(measuredRatio(96, [0, 0], [10, 0], 0)).toBeNull();
});

test("the suggestion and the lines to check come from the issues", () => {
  expect(suggestedScale([issue("scale_unconfirmed", "1", "96")])).toBe(96);
  expect(suggestedScale([])).toBeNull();
  expect([...checkHandles([issue("ambiguous_pairing", "A"), issue("noise_segments_skipped", "B")])]).toEqual(["A"]);
});

test("a new scale takes the new offsets and keeps what was typed", () => {
  const c = (x: number): FloorCandidate => ({ key: "plan-1", title: "GROUND", bbox: { min: [0, 0], max: [1, 1] }, entity_counts: {}, proposed_offset: { x, y: 0, source: "inferred" } });
  const rows = initialRows([c(10)]).map((r) => ({ ...r, name: "Mine" }));
  expect(initialRows([c(10)])[0].name).toBe("GROUND");
  expect(refreshRows(rows, [c(20)], false)[0].offsetX).toBe("10");
  expect(refreshRows(rows, [c(20)], true)[0]).toMatchObject({ offsetX: "20", name: "Mine" });
});
