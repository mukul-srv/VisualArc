import { expect, test } from "vitest";
import { projectOfTab, tabFromUrl } from "./tabs";
import { floorNames, groupChanges, showValue } from "./version-diff";

test("every change is listed, grouped and named; unknown fields keep their own name", () => {
  const names = floorNames({ floors: [{ id: "floor-0", name: "Old" }, { id: "floor-1", name: "Gone" }] }, { floors: [{ id: "floor-0", name: "Ground" }] });
  expect(names).toEqual({ "floor-0": "Ground", "floor-1": "Gone" });
  const groups = groupChanges(
    [
      { path: ["floors", "floor-0", "name"], kind: "changed", before: "Old", after: "Ground" },
      { path: ["materials", "floor-1/wall-2"], kind: "removed", before: "brick" },
      { path: ["floors", "floor-1"], kind: "removed", before: {} },
      { path: ["future_field"], kind: "added", after: 1 },
    ],
    names,
  );
  expect(groups.map((g) => [g.title, g.items.map((i) => i.label)])).toEqual([
    ["Floors and edits", ["Ground (floor-0) > name", "Gone (floor-1)"]],
    ["Materials", ["Gone (floor-1)/wall-2"]],
    ["Other field: future_field", ["whole value"]],
  ]);
});

test("values are shown in full", () => {
  expect([null, "", "a", 0, false, { a: [1] }].map(showValue)).toEqual(["none", '""', "a", "0", "false", '{"a":[1]}']);
});

test("only project, plan and model tabs of a project name one", () => {
  const of = (path: string, q = "") => projectOfTab(tabFromUrl(path, q)!);
  expect(of("/app/projects/p1", "section=versions")).toBe("p1");
  expect(of("/app/projects/p1/plan/floor-0")).toBe("p1");
  expect(of("/app/projects/p1/model")).toBe("p1");
  expect(of("/app/models/g1")).toBeNull();
  expect(of("/app")).toBeNull();
  expect(projectOfTab(undefined)).toBeNull();
  expect(projectOfTab({ key: "project:x", kind: "project", title: "x", href: "/app/projects/%E0%A4%A" })).toBeNull();
});
