import { expect, test } from "vitest";
import { buildRows, INITIAL_EXPANDED, keyAction, type ExplorerData } from "./explorer";
import type { Floor } from "./project";

const floor = (id: string, name: string, mm: number) => ({ id, name, elevation: { value: mm } }) as unknown as Floor;
const proj = (id: string, role = "owner") => ({ id, name: `P-${id}`, role, floor_count: 2, version: 1, updated_at: "", thumbnail: null });
const data = (over: Partial<ExplorerData> = {}): ExplorerData => ({ projects: [proj("a")], floors: {}, unsaved: [], ...over });
const ids = (d: ExplorerData, open: string[]) => buildRows(d, new Set(open)).map((r) => r.id);

test("collapsed projects show only the groups and project rows", () => {
  expect(ids(data(), INITIAL_EXPANDED)).toEqual(["g:projects", "p:a", "g:unsaved", "none:unsaved"]);
  expect(ids(data(), [])).toEqual(["g:projects", "g:unsaved"]);
});

test("expanding a project shows loading, then floors (lowest first) with plan and model leaves, then sections", () => {
  const open = [...INITIAL_EXPANDED, "p:a"];
  expect(ids(data(), open)).toContain("loading:a");
  const d = data({ floors: { a: [floor("f2", "Upper", 3000), floor("f1", "Ground", 0)] } });
  expect(ids(d, [...open, "f:a:f1"])).toEqual([
    "g:projects", "p:a", "f:a:f1", "plan:a:f1", "model:a:f1", "f:a:f2", "sec-parameters:a", "sec-versions:a", "sec-sharing:a", "g:unsaved", "none:unsaved",
  ]);
});

test("roles limit the leaves: viewers get no plan and no sharing", () => {
  const d = data({ projects: [proj("a", "viewer")], floors: { a: [floor("f1", "G", 0)] } });
  const r = ids(d, [...INITIAL_EXPANDED, "p:a", "f:a:f1"]);
  expect(r).not.toContain("plan:a:f1");
  expect(r).toContain("model:a:f1");
  expect(r).not.toContain("sec-sharing:a");
});

test("leaves carry the hrefs the tab mapping reads", () => {
  const d = data({ floors: { a: [floor("f1", "G", 0)] } });
  const rows = buildRows(d, new Set([...INITIAL_EXPANDED, "p:a", "f:a:f1"]));
  const href = (id: string) => rows.find((r) => r.id === id)?.href;
  expect(href("plan:a:f1")).toBe("/app/projects/a/plan/f1");
  expect(href("model:a:f1")).toBe("/app/projects/a/model?floor=f1");
  expect(href("sec-versions:a")).toBe("/app/projects/a?section=versions");
  expect(href("p:a")).toBe("/app/projects/a");
});

test("unsaved models list only standalone generations", () => {
  const g = (id: string, project_id: string | null) => ({ generation_id: id, name: null, created_at: "", project_id, project_name: null, floor_id: null, floor_name: null });
  const d = data({ unsaved: [g("g1", null), g("g2", "a")] });
  const rows = buildRows(d, new Set(INITIAL_EXPANDED));
  expect(rows.find((r) => r.id === "u:g1")?.href).toBe("/app/models/g1");
  expect(rows.find((r) => r.id === "u:g2")).toBeUndefined();
});

test("keys follow the tree pattern", () => {
  const d = data({ floors: { a: [floor("f1", "G", 0)] } });
  const rows = buildRows(d, new Set([...INITIAL_EXPANDED, "p:a"]));
  expect(keyAction(rows, "g:projects", "ArrowDown")).toEqual({ type: "focus", id: "p:a" });
  expect(keyAction(rows, "g:projects", "ArrowUp")).toBeNull();
  expect(keyAction(rows, "p:a", "ArrowRight")).toEqual({ type: "focus", id: "f:a:f1" }); // already open: first child
  expect(keyAction(rows, "p:a", "ArrowLeft")).toEqual({ type: "collapse", id: "p:a" });
  expect(keyAction(rows, "f:a:f1", "ArrowRight")).toEqual({ type: "expand", id: "f:a:f1" });
  expect(keyAction(rows, "f:a:f1", "ArrowLeft")).toEqual({ type: "focus", id: "p:a" }); // closed: parent
  expect(keyAction(rows, "sec-versions:a", "ArrowRight")).toBeNull();
  expect(keyAction(rows, "p:a", "Enter")).toEqual({ type: "activate", id: "p:a" });
  expect(keyAction(rows, "p:a", "Home")).toEqual({ type: "focus", id: "g:projects" });
  expect(keyAction(rows, "p:a", "End")?.type).toBe("focus");
  expect(keyAction(rows, "p:a", "x")).toBeNull();
  expect(keyAction(rows, "zzz", "ArrowDown")).toBeNull();
});

test("a project without a role is treated as a viewer: no plan, no sharing", () => {
  const d = data({ projects: [{ ...proj("a"), role: undefined } as unknown as ReturnType<typeof proj>], floors: { a: [floor("f1", "G", 0)] } });
  const r = ids(d, [...INITIAL_EXPANDED, "p:a", "f:a:f1"]);
  expect(r).not.toContain("plan:a:f1");
  expect(r).not.toContain("sec-sharing:a");
});
