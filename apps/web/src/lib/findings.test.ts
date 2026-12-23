import { expect, test } from "vitest";
import { answersFor, bandOf, canonicalCheck, checkLabel, ignoreOp, parseCheck, type Finding } from "./findings";
import { applyOps, type EditModel, type Pt } from "./plan-edit";

const model: EditModel = {
  walls: [{ id: "wall-001", start: [0, 100], end: [8000, 100], thickness: 200, handles: ["A"], provenance: "source_extracted" }],
  openings: [{ id: "opening-001", kind: "door", start: [1000, 100], end: [1900, 100], wall_id: "wall-001", width: 900, height: null, sill: 0, provenance: "source_extracted", handles: ["M"] }],
  rooms: [],
};
const seg = (handle: string, ...p: [number, number, number, number]) => ({ p, handle });
const finding = (handles: string[], position: Pt | null = null): Finding => ({ code: "line_without_wall", message: "m", position, handles, confirmed_by: null });

test("a missing, unreadable or inconsistent check is never shown as checked", () => {
  for (const x of [undefined, null, "checked", {}, { status: "checked" }, { status: "checked", open: 2, confirmed: 0 }, { status: "to_check", open: 0, confirmed: 0 }, { status: "ok", open: 0, confirmed: 0 }, { status: "checked", open: 0, confirmed: -1 }])
    expect(parseCheck(x).status).toBe("not_checked");
  expect(parseCheck({ status: "checked", open: 0, confirmed: 2 })).toEqual({ status: "checked", open: 0, confirmed: 2 });
  expect(canonicalCheck(null).status).toBe("not_checked");
  expect(canonicalCheck({ check: { status: "not_checked", findings: [] } }).status).toBe("not_checked");
  expect(canonicalCheck({ check: { status: "to_check", findings: [{}, {}] } })).toEqual({ status: "to_check", open: 2, confirmed: 0 });
  expect(["checked", "to_check", "not_checked"].map((status) => checkLabel({ status, open: 3, confirmed: 0 } as never))).toEqual(["Checked", "3 to check", "Not checked"]);
});

test("a band is two parallel lines over the same length, measured as drawn; anything else is not guessed", () => {
  expect(bandOf([seg("a", 0, 0, 3000, 0), seg("b", 3000, 137, 0, 137)])).toEqual({ start: [0, 68.5], end: [3000, 68.5], thickness: 137 });
  const diagonal = bandOf([seg("a", 0, 0, 3000, 4000), seg("b", -80, 60, 2920, 4060)])!;
  expect(diagonal.thickness).toBeCloseTo(100, 6);
  expect(bandOf([seg("a", 0, 0, 3000, 0)])).toBeNull(); // one line
  expect(bandOf([seg("a", 0, 0, 3000, 0), seg("b", 0, 137, 2500, 137)])).toBeNull(); // ends differ
  expect(bandOf([seg("a", 0, 0, 3000, 0), seg("b", 0, 1000, 3000, 1000)])).toBeNull(); // a room, not a wall
  expect(bandOf([seg("a", 0, 0, 3000, 0), seg("b", 0, 137, 3000, 137), seg("c", 500, 0, 900, 90)])).toBeNull(); // something else is drawn
});

test("answers: lines away from a wall become the wall that is drawn", () => {
  const segs = [seg("a", 500, 3000, 500, 5000), seg("b", 650, 3000, 650, 5000), seg("z", 0, 0, 9, 9)];
  const [a, ...more] = answersFor(finding(["a", "b"], [575, 4000]), model, segs, [{ id: "e4" }]);
  expect(more).toEqual([]);
  expect(a).toEqual({ label: "Wall", ops: [{ op: "add_wall", id: "e5", start: [575, 3000], end: [575, 5000], thickness: 150 }] });
});

test("answers: lines across a wall become a door, window or opening of the drawn width, never over another opening", () => {
  const jambs = (x: number) => [seg("a", x, 0, x + 1203, 0), seg("b", x, 200, x + 1203, 200)];
  const got = answersFor(finding(["a", "b"], [4000, 100]), model, jambs(3500), []);
  expect(got.map((g) => g.label)).toEqual(["Door", "Window", "Opening"]);
  expect(got[1].ops[0]).toMatchObject({ op: "add_opening", id: "e1", kind: "window", start: [3500, 100], end: [4703, 100], wall: { handles: ["A"] } });
  expect(answersFor(finding(["a", "b"]), model, jambs(1500), [])).toEqual([]);
});

test("answers: a finding on an opening offers the other kinds, or the wall without it; one with nothing drawn only ignore", () => {
  const got = answersFor(finding([], [1400, 120]), model, [], []);
  expect(got.map((g) => g.label)).toEqual(["Wall", "Window", "Opening"]);
  expect(applyOps(model, got[0].ops).openings).toEqual([]);
  expect(applyOps(model, got[1].ops).openings[0].kind).toBe("window");
  expect(applyOps(model, got[2].ops).openings[0].kind).toBe("opening");
  expect(answersFor(finding(["gone"], [5000, 3000]), model, [], [])).toEqual([]);
  expect(answersFor(finding([]), model, [], [])).toEqual([]);
});

test("ignoring keeps what was answered and changes no geometry", () => {
  const op = ignoreOp("e1", finding(["a"], [1, 2]));
  expect(op).toEqual({ op: "ignore_finding", id: "e1", code: "line_without_wall", message: "m", position: [1, 2], handles: ["a"] });
  expect(applyOps(model, [op])).toEqual(model);
});
